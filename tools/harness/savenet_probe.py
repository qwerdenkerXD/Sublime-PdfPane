"""The save net, stage 1: rows 1-37 of its design (docs/PLAN.md, "The save
net, stage 1"), rows 39-41 of its review's fixes (F1, F3, F4), and rows
42-84 of the kept tab (design v3.7.1; 44, 56, 57 and 77 are in print_probe,
test_wiring, test_savenet and boot_probe's start row), against the real
pdfpane.py and viewer.py, real mutool writes, and copies of verify.pdf in
folders whose names have spaces.

The Sublime around them is a model built from what was measured on 4213
(design §3), and only that:

  * on_pre_save then on_post_save once per view of the buffer, the keyed
    original first: pre, pre, post, post -- for a save that completes and
    for one that fails alike;
  * the write goes to the buffer's file name as it is after every
    on_pre_save; a parent that is not a folder fails it, and so does a file
    that cannot be opened for writing: Sublime's box, the buffer stays
    dirty, and a close, window close or exit that was waiting on it stays,
    with no on_pre_close;
  * the close chain: on_window_command, pre, on_post_window_command, post,
    on_pre_close. A window close, an exit and Save All: the first buffer's
    pre before on_post_window_command, every later buffer's after it, with
    only activation events between (and whatever a row puts there);
  * Don't Save on a view that is not the buffer's last closes it and keeps
    the buffer in the clone;
  * ctrl+s in a keyed view is PdfPane's binding and reaches
    on_text_command; File > Save and every save PdfPane runs itself reach
    no command hook; the tab's x closes with no command hook at all;
  * a retarget makes Sublime read the file into a buffer that is not dirty,
    about a second later; 4213's set_name kept the file name on a
    key-bound detach (save-net/unnamed), but cleared it from a callback on
    a dirty tab (SG R-12; the cause is RN-1's);
  * diag312 (design v3.13, rules 1 and 2): on a read-only buffer only the
    buffer's first read raises on_load, and a later Revert or re-read lands
    the bytes silently; a Revert issued inside a TextCommand reads nothing,
    and Sublime's own re-read after the retarget brings the bytes;
  * the honest model (the v3.6 attack's ro_plant and mod_plant): read-only
    is the buffer's, and an edit on a read-only buffer is refused, a
    plugin's included (rig F-RO); a replace with the text already there is
    no change (IDENT=1, unmeasured: the harsher guess); a restored or
    project tab's buffer comes back read-only (unmeasured, the harsher
    guess);
  * one input panel per window, and a second show_input_panel cancels the
    first at once (rigcheck-1017).

What is NOT measured is an option of the model, and a row that needs one
says "UNREAL option" in its label: a timer that comes due inside a save's
gap between on_pre_save and the write; on_post_save withheld; Cancel after
on_pre_close; a retarget whose file_name() is the resolved path (row 83);
on_pre_save once per buffer instead of once per view (shown, never
counted). A row whose Sublime half is modelled says "[model]". The
colour scheme is not the save net: sync_scheme is stubbed. Sublime's own
rename commands (Default/rename.py and Default/side_bar.py, 4213) are
transcribed line by line below.

Every row runs a control first: a plain tab whose mark ctrl+s writes, once,
into a PDF that stays a PDF. And after every row the sentinel (row 33): no
buffer names the refusal path or a pdfpane-save-* file, the refusal path's
folder does not exist, and no pdfpane-save-* file is left in the temp
folder.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 savenet_probe.py [ROW ...]
"""
import atexit
import io
import contextlib
import functools
import os
import re
import shutil
import stat
import sys
import tempfile
import queue as queues
import threading
import time
import traceback
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import sublime_plugin
import reloads
# boot.py's first load, through the harness's model of Sublime's loader
# (SUB+): the rows run on boot's generation of core/, and a route to another
# one rebinds these names, with every patch below (reloads.install).
V, P, R, savenet = reloads.start()

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "PdfPane"))
FIXTURE = os.path.join(REPO, "tests", "fixtures", "verify.pdf")
SMALL = os.path.join(REPO, "tests", "fixtures", "outline.pdf")
# Read from the product, never recomputed: a path worked out here would go on
# naming the folder the product used to refuse at after it moves.
REFUSAL_FOLDER = os.path.dirname(P.PdfPaneListener.REFUSAL)

ROOT = tempfile.mkdtemp(prefix="savenet probe ")
TEMP = os.path.join(ROOT, "the temp folder")
os.makedirs(TEMP)
tempfile.tempdir = TEMP                 # where the decoys go, to be counted


def _cleanup():
    for folder, _dirs, names in os.walk(ROOT):
        for name in names:
            try:
                os.chmod(os.path.join(folder, name), 0o644)
            except OSError:
                pass
    shutil.rmtree(ROOT, ignore_errors=True)


atexit.register(_cleanup)

FAIL = []
UNKNOWN = set()
PREFIX = [""]               # what an uncounted option's lines carry


def check(label, ok, detail=""):
    print("%s%-74s %s %s" % (PREFIX[0], label, "PASS" if ok else "FAIL",
                             detail))
    if not ok:
        FAIL.append(label)


# ------------------------------------------------------------- the backend

class Gated:
    """The real MuPDF backend, with geometry() held at a gate (a tab still
    loading) or failing (a load that fails), its flush able to
    fail as a held file does, and every write refused on a file the fake
    _winapi holds. Everything else is the real thing."""

    def __init__(self, real):
        self.real = real
        self.gate = threading.Event()
        self.gate.set()
        self.during_write = None    # what happens to the file during a run
        self.geometry_fails = False
        self.write_fails = None

    def __getattr__(self, name):
        return getattr(self.real, name)

    geometry_progress = True        # the real one's count goes through

    def geometry(self, pdf, password=None, **counted):
        self.gate.wait(30)
        if self.geometry_fails:
            raise R.RendererError("geometry failed (the probe)")
        return self.real.geometry(pdf, password=password, **counted)

    def apply_annotations(self, pdf, *args, **kwargs):
        """The flush's one run (step 12a)."""
        if self.during_write is not None:
            self.during_write(pdf)
        if self.write_fails is not None:
            raise self.write_fails
        self._writable(pdf)
        return self.real.apply_annotations(pdf, *args, **kwargs)

    def _writable(self, pdf):
        """mutool's open fails on a file the model's share modes hold."""
        if WINAPI.held(pdf):
            raise SharingViolation(13, "mutool: cannot open the file "
                                   "(held)", pdf)


REAL = R.detect_backend("mupdf")
BACKEND = Gated(REAL)


# ---------------------------------------------------------------- the model

class Buf:
    _next = [1000]

    def __init__(self, name=None, text="", modified=False, scratch=True):
        Buf._next[0] += 1
        self.bid = Buf._next[0]
        self.name = name
        self.text = text
        self.modified = modified
        self.scratch = scratch
        # Read-only is the BUFFER's (sublime.py: "Set the read only property
        # on the buffer"), and an edit on a read-only buffer is refused, a
        # plugin's included (the v3.6 attack's ro_plant, rig F-RO).
        self.read_only = False
        self.views = []
        # The file state Sublime records for the buffer (box-diag): None
        # for a buffer it never read or saved (new_file); ("read", path)
        # after it read the file; ("saved", path) after a completed save;
        # ("failed", path) after a failed save on a buffer it never read.
        self.state = None
        # The identity of the file its last read read (savenet.identity),
        # which Sublime's watcher compares with the disk (R16 (a), 15a).
        self.read_identity = None
        # How often Sublime has read a file into it: a buffer made with a
        # name is one Sublime loaded (restored, a text file); new_file's has
        # never been read (diag312's rule 1 counts from here).
        self.reads = 1 if name else 0
        # Where its last failed write failed (write_file's answer), and
        # whether its next queued save opens Save As instead (link 1).
        self.failed = None
        self.save_as_next = False
        self.undo = []              # the texts Sublime's undo goes back to
        # Every PhantomSet made through a view of it: phantoms belong to the
        # buffer (rig "Phantoms across views", 3/3).
        self.phantom_sets = []
        # And the phantoms themselves, whichever view added them: the
        # harness's one fake of the buffer's side (sublime.ViewPhantoms).
        self.phantoms = sublime.PhantomStore()
        # Its PER_BUFFER settings (reload_file_on_change).
        self.settings = {}

    def watched(self):
        """Does Sublime watch this buffer's file -- its reload_file_on_change,
        set on it or his Preferences'? The measured rule (rig 'F1 arms
        (2911739)' R-1, R-3, R-4, R-2 kept): with it False Sublime neither
        re-reads the file nor boxes "changed on disk" for the buffer -- not
        at a retarget (a put-back), not at an outside change; with it True,
        box-diag's model (R-1 (c), R-5 'erased': the controls)."""
        return bool(self.settings.get("reload_file_on_change",
                                      RFOC_PREF[0]))

    def has_state(self):
        """Does Sublime hold a file state for it: read or saved, not a
        buffer it never read (v3.11's, diag312)."""
        return self.state is not None and self.state[0] != "failed"

    def dirty(self):
        return self.modified and not self.scratch

    def live(self):
        return sorted((v for v in self.views if v.valid), key=lambda v: v.vid)

    def hooked(self):
        """The views a save's hooks reach: the live ones still in their
        window. A tab closed without a hook (hookless_close) answers
        is_valid() and may stay among its buffer's views, but no save of the
        buffer runs its hooks (the CLOSE-SELECTED pilot: the clone's ctrl+s
        fired its own pre and post, and no divert)."""
        return [v for v in self.live() if v in v.win.views_]


class _BufferHandle:
    def __init__(self, buf): self.buf = buf
    def views(self): return [sublime.fresh(v) for v in self.buf.live()]
    def id(self): return self.buf.bid
    def file_name(self): return self.buf.name


class Win:
    _next = [1]
    other_panel = None          # a panel a row put up (find, output.exec)
    front_sheet = None          # a sheet a row put in front (RF-SH)

    def __init__(self):
        Win._next[0] += 1
        self.wid = Win._next[0]
        self.views_ = []
        self.active = None
        sublime._windows.append(self)

    def id(self): return self.wid
    def views(self, include_transient=False):
        return [v for v in self.views_ if v.valid]
    def active_view(self): return self.active

    def new_file(self, flags=0):
        return View(Buf(), self)

    def find_open_file(self, name):
        for view in self.views():
            if view.file_name() == name:
                return view
        return None

    def panels(self):
        # One input panel per window (measured: one input-panel view per
        # window): WIN's is PANELS, every other window its own.
        if self is WIN:
            return PANELS
        return self.__dict__.setdefault("own_panels", Panels())
    def run_command(self, name, args=None):
        # pwfocus's withdraw: hide_panel {"cancel": true} closes this
        # window's input panel, and Sublime calls its on_cancel on a LATER
        # tick (RF-5: 8-9 ms after), not inside the call.
        if name == "hide_panel" and self.panels().up is not None:
            sublime.set_timeout(self.panels().cancel, 9)
    def focus_view(self, view):
        # Sublime's focus_view fires the activation (R7's T1) -- unless the
        # view is in front already.
        if self.active is view:
            return
        self.active = view
        if view is not None:
            self.__dict__.setdefault("group_front", {})[view.group] = view
        if L is not None and view is not None and view.valid:
            L.on_activated(view)
            L.on_activated_async(view)
    def active_sheet(self):
        # The tab in front (RF-SH): the active view's sheet, while it is
        # open -- or a sheet a row put in front (an image: no view).
        if getattr(self, "front_sheet", None) is not None:
            return self.front_sheet
        view = self.active
        return view.sheet() if view is not None and view.valid else None
    def active_panel(self):
        # An input panel up (ours or not), else a panel a row put up (find,
        # the console, output.exec).
        if self.panels().up is not None:
            return "input"
        return getattr(self, "other_panel", None)

    def show_input_panel(self, caption, initial, on_done, on_change,
                         on_cancel):
        return self.panels().show(caption, on_done, on_cancel, initial)
    def active_group(self): return 0
    def num_groups(self):
        return 1 + max([view.group for view in self.views()] or [0])
    def active_view_in_group(self, group):
        # The view in front in that group: the last focused there, else the
        # last opened there.
        front = self.__dict__.get("group_front", {}).get(group)
        if front is not None and front in self.views():
            return front
        views = [view for view in self.views() if view.group == group]
        return views[-1] if views else None
    def project_data(self): return None
    def find_output_panel(self, name): return None

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        UNKNOWN.add("window." + attr)
        return lambda *a, **k: None


_HarnessPhantoms = sublime.PhantomSet


class BufferPhantoms(_HarnessPhantoms):
    """Sublime's PhantomSet as the rig measured it ("Phantoms across views",
    3/3, PdfPane not installed): a phantom added through any view of a buffer
    shows in every view of it, whatever the key; update() acts on this set's
    own phantoms only, and only through a view the API can still find -- one
    gone from every window reaches nothing, so its phantoms stay."""

    def __init__(self, view, key):
        _HarnessPhantoms.__init__(self, view, key)
        buf = getattr(view, "buf", None)
        if buf is not None:
            buf.phantom_sets.append(self)

    def update(self, phantoms):
        view = self.view
        if getattr(view, "buf", None) is not None and not reachable(view):
            return
        _HarnessPhantoms.update(self, phantoms)


def reachable(view):
    return view.valid and view in view.win.views_


def erase_phantoms(view, key):
    """view.erase_phantoms(key): buffer-wide, whichever view added them,
    through a view the API can still find."""
    if reachable(view):
        sublime.ViewPhantoms.erase_phantoms(view, key)


def shown(buf, key="pdfpane"):
    """The phantoms of `key` the buffer holds: what every view of it lays,
    as Phantoms (region, content, layout, on_navigate, id), by point."""
    store = buf.phantoms
    found = []
    for phantom_id, (k, content, layout, nav) in store.info.items():
        if k == key and phantom_id in store.at:
            point = store.at[phantom_id]
            phantom = sublime.Phantom(sublime.Region(point), content, layout,
                                      nav)
            phantom.id = phantom_id
            found.append(phantom)
    return sorted(found, key=lambda p: (p.region.a, p.id))


#: The buffer's settings, as measured (rig 'F1 arms (2911739)', f1-pvcheck x2,
#: 4215): set or erased through one view, every view of the buffer reads
#: the new value. atomic_save and every other key stay per view.
PER_BUFFER = ("reload_file_on_change",)
#: His Preferences' reload_file_on_change (Sublime's default true).
RFOC_PREF = [True]
#: THE BELT (F1): something keeps every buffer's reload_file_on_change true
#: -- another plugin, or he -- so PdfPane's False never stands and its
#: dormant read-back runs as before F1. The rows of the read-back machinery
#: (125-249) run under it: they test the belt. Set by the runner per row
#: (BELT_ROWS), never by reset(), so a row's own resets keep it.
BELT = [False]


class ViewSettings(sublime._Settings):
    """A view's settings over his Preferences, as Sublime layers them: a
    key the view does not set reads his own value (atomic_save: ATOMIC).
    A PER_BUFFER key lives on the view's buffer (the measured rule)."""

    def __init__(self, buf=None):
        sublime._Settings.__init__(self)
        self.buf = buf

    def get(self, k, d=None):
        if k in PER_BUFFER and self.buf is not None:
            if k in self.buf.settings:
                return self.buf.settings[k]
            return RFOC_PREF[0] if k == "reload_file_on_change" else d
        if k == "atomic_save" and k not in self:
            return ATOMIC[0]
        if k == "save_on_focus_lost" and k not in self \
                and SOFL_PREF[0] is not None:
            return SOFL_PREF[0]
        return dict.get(self, k, d)

    def set(self, k, v):
        if k in PER_BUFFER and self.buf is not None:
            self.buf.settings[k] = True if BELT[0] else v
            return
        self[k] = v

    def erase(self, k):
        if k in PER_BUFFER and self.buf is not None:
            self.buf.settings.pop(k, None)
            return
        self.pop(k, None)

    def has(self, k):
        """True for a key his Preferences set too (rig n0-ph): has() cannot
        tell a value set on the view from an inherited one."""
        return k in self or k == "atomic_save"


class View(sublime.View):
    """A view. Its run_command is the real module's (sublime.View's frame,
    which the declined-reload rule's (b) reads on the async thread), and
    what the command does is _run's."""
    _next = [10]
    transient = False           # RF-TR: a Goto Anything preview's sheet
    semi = False                # a side-bar preview's (semi-transient)

    def __init__(self, buf, win):
        View._next[0] += 1
        self.vid = View._next[0]
        self.buf = buf
        self.win = win
        buf.views.append(self)
        win.views_.append(self)
        win.active = self
        self._s = ViewSettings(buf)
        self.valid = True
        self.status = {}
        self.caption = ""
        self.commands = []
        self.y = 0.0
        # Whether a read of its buffer has reached this view: a clone made
        # after the buffer's reads has seen none, and its first read fires
        # its on_load (the measured first-read rule; 15c, design
        # 14.23.17.19 C). Views made with the buffer saw its loading read.
        self.read_seen = not buf.views[:-1]

    def id(self): return self.vid
    def is_valid(self): return self.valid
    def window(self): return self.win if self.valid else None
    def file_name(self): return self.buf.name
    def sheet(self):
        # Its own sheet: a tab's id and view (pwfocus's "in front", RF-SH);
        # transient (a Goto Anything preview) or semi-transient (a side-bar
        # preview) as a row makes it (RF-TR).
        return types.SimpleNamespace(
            id=lambda: self.vid, view=lambda: self,
            is_transient=lambda: self.transient,
            is_semi_transient=lambda: self.semi)
    def sheet_id(self): return self.vid
    def encoding(self):
        return ("Hexadecimal" if getattr(self.buf, "hexadecimal", False)
                else getattr(self.buf, "encoding_read", "UTF-8"))
    def clear_undo_stack(self):
        # Its save point: is_dirty() reads against it, so a clear on a dirty
        # buffer reads False (design 1.2, measured).
        self.commands.append("clear_undo_stack")
        del self.buf.undo[:]
        self.buf.modified = False
    def settings(self): return self._s
    def buffer(self): return _BufferHandle(self.buf)
    def buffer_id(self): return self.buf.bid
    def set_status(self, key, value):
        self.status[key] = value
        if "\n" in str(value):         # batch 3 (b4): a value is one line
            NEWLINES.append((key, value))
    def erase_status(self, key): self.status.pop(key, None)
    def get_status(self, key): return self.status.get(key, "")
    def set_scratch(self, flag): self.buf.scratch = flag
    def is_scratch(self): return self.buf.scratch
    def is_dirty(self): return self.buf.dirty()
    def erase_phantoms(self, key): erase_phantoms(self, key)

    # Its phantoms are its buffer's, reached only while the view is (a view
    # gone from every window reaches none: BufferPhantoms).
    def phantom_store(self): return self.buf.phantoms

    def add_phantom(self, key, region, content, layout, on_navigate=None):
        if not reachable(self):
            return 0
        return sublime.ViewPhantoms.add_phantom(self, key, region, content,
                                                layout, on_navigate)

    def query_phantoms(self, ids):
        if not reachable(self):
            return [sublime.Region(-1) for _ in ids]
        return sublime.ViewPhantoms.query_phantoms(self, ids)

    def erase_phantom_by_id(self, phantom_id):
        if reachable(self):
            sublime.ViewPhantoms.erase_phantom_by_id(self, phantom_id)
    # Its pane in the window: the group it is in, and the window x where
    # that group's pane starts. A press's window point converts by the
    # view's own pane and viewport (Sublime's window_to_layout).
    group = 0
    left = 0.0

    def window_to_layout(self, point):
        return (point[0] - self.left, point[1] + self.y)
    # A file still being read in (Sublime's own); the model's are read.
    def is_loading(self): return getattr(self.buf, "loading", False)
    def set_name(self, name): self.caption = name   # 4213: keeps file_name
    def name(self): return self.caption
    def size(self): return len(self.buf.text)

    def substr(self, region):
        return self.buf.text[region.begin():region.end()]

    def find(self, pattern, start, flags=0):
        """The first match of the regex at or after `start`; Region(-1, -1)
        when there is none, as 4213 answers."""
        found = re.compile(pattern).search(self.buf.text, start)
        if found is None:
            return sublime.Region(-1, -1)
        return sublime.Region(found.start(), found.end())

    def line(self, point):
        text = self.buf.text
        begin = text.rfind("\n", 0, point) + 1
        end = text.find("\n", point)
        return sublime.Region(begin, len(text) if end < 0 else end)

    def retarget(self, name):
        if name is None:
            raise TypeError("String required")
        if RESOLVED[0]:
            # UNREAL option (row 83): file_name() answers what Sublime made
            # of the name -- here the path with its links resolved, as an
            # 8.3 TEMP expanded or a junctioned package would be.
            name = os.path.realpath(name)
        name = name or None     # retarget(""): no name (4213, measured)
        same = self.buf.name == name
        self.buf.name = name
        if same:
            return              # a retarget to the same path: nothing (bd-f)
        # About two seconds later (box-diag: 1.67-2.09 s inside a save) Sublime
        # compares the state it recorded for the buffer with the file it is
        # now named after: dirty and not matching, "changed on disk"; clean,
        # a silent reload (bd-c), whose on_load is the event.
        buf, view = self.buf, self
        sublime.set_timeout(lambda: changed_check(buf, name, view), 1800)

    def _run(self, name, args=None):
        if name == "save" and ASYNC.on_it():
            # From the async thread (a focus-lost saver's handler): the save
            # runs on the UI thread, and the async thread waits in its
            # run_command until it is done (RJ16e: the pre sees it there).
            return ASYNC.ask_main(self, args or {})
        self.commands.append(name)
        if name == "save":
            # With no arguments its on_post_save runs inside the command
            # (diag312): synchronous. {"async": true} is File > Save's.
            args = args or {}
            return save_buffer(self.buf, origin=self,
                               sync=not args.get("async"),
                               quiet=bool(args.get("quiet")))
        if name == "pdf_pane_replace":
            text = (args or {}).get("text", "")
            if self.buf.read_only:
                REFUSED_EDITS.append((self.vid, len(text)))
                return
            if text == self.buf.text:
                # The same text again is not a change (the honest model's
                # IDENT=1: unmeasured, and the harsher assumption).
                return
            self.buf.undo.append(self.buf.text)
            self.buf.text = text
            self.buf.modified = True
        if name == "pdf_pane_splice":
            # PdfPaneSpliceCommand: one replace with read-only lifted around
            # it, a region outside the buffer refused (the find's host line).
            a, b, text = args["a"], args["b"], args["text"]
            if not 0 <= a <= b <= len(self.buf.text):
                return
            self.buf.undo.append(self.buf.text)
            self.buf.text = self.buf.text[:a] + text + self.buf.text[b:]
            self.buf.modified = True
        if name == "undo":
            # Sublime's own undo, where nothing replaced it (Edit > Undo from
            # the menu, unmeasured; ctrl+z in a save's gap, A1): every edit a
            # plugin's TextCommand made is on the stack (R41: the clear's
            # splice too), and a read leaves it there (unmeasured: the
            # harsher guess). On a read-only buffer it does nothing (F-RO's
            # rule for an edit; R41 lifted read-only to undo), unless the
            # UNREAL option says it ignores read-only.
            if self.buf.undo and (UNDO_IGNORES_READ_ONLY[0]
                                  or not self.buf.read_only):
                self.buf.text = self.buf.undo.pop()
                self.buf.modified = True
        if name == "revert":
            return revert(self)
        if name == "pdf_pane_touch":
            # An insert and its erase: a change Sublime counts (rig V310-1),
            # the text as it was; refused on a read-only buffer (F-RO).
            if self.buf.read_only:
                REFUSED_EDITS.append((self.vid, 0))
                return
            self.buf.modified = True

    def close(self):
        """Closed by code (_open_failed): no prompt, no command hook."""
        L.on_pre_close(self)
        self.valid = False

    def viewport_position(self): return (0.0, self.y)
    # Its group's width: a narrower group, a narrower viewport.
    width_px = 840.0

    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (self.width_px, 900.0)
    # Its rows as Sublime lays them: each page's line at its top in the
    # buffer's Viewer's Layout, its image once below it -- unless this view
    # wraps a page's line where the tab does not (Split View keeps
    # word_wrap auto, NO-CLONE2 (x)): `taller`, page -> px, sets that
    # line's extra rows, and every line below it lies that much lower
    # (NO-CLONE2 (a) far: the clone 143 px taller on rotated-and-large.pdf,
    # line 1 the same). A clone's extent is its own rows'; the tab's own
    # reading stays the model's figure.
    taller = {}

    def _laid(self):
        """The Layout this view's lines lay out by, or None. None too while
        they are no page lines -- a read-back's bytes stand in the buffer --
        or their images are not up (write_buffer's replace before its push):
        then a line is one row, the phantoms all at one point past them, and
        a far view's y lies below every line (FINDING 2's reading)."""
        for viewer in list(V.VIEWERS.values()):
            if viewer.view.buf is self.buf and viewer.layout is not None:
                if viewer._pushed is None or self.buf.text.count(
                        "\n") != viewer.n_pages() - 1:
                    return None
                return viewer.layout
        return None

    def text_to_layout(self, point):
        layout = self._laid()
        row = int(point)                # the model's text_point is the row
        if layout is None:
            return (0.0, row * self.line_height())
        offsets = layout.offsets()
        top = offsets[row] if row < len(offsets) else layout.total_height()
        return (0.0, top + sum(px for page, px in self.taller.items()
                               if page < row))

    def layout_extent(self):
        if self.settings().get("pdf_pane_path"):
            # The tab laid out whole while its buffer is page lines, as
            # Sublime lays it out by on_ready (fresh-open landings, step 0):
            # the model's figure was a constant, a layout that never came.
            # Its page lines' images need not be up (the clone's rows do).
            # Over anything else -- a read-back's bytes -- the bytes' own
            # rows, which no Layout takes for pages: the old constant did,
            # at a chrome of 154, and a poll a row plants over the bytes
            # recalibrated by it.
            for viewer in list(V.VIEWERS.values()):
                if viewer.view.buf is self.buf and viewer.layout is not None:
                    if self.buf.text.count("\n") == viewer.n_pages() - 1:
                        return (800.0, viewer.layout.total_height())
                    return (800.0, (self.buf.text.count("\n") + 1)
                            * self.line_height())
            return (800.0, 90000.0)
        layout = self._laid()
        if layout is None:
            return (800.0, 90000.0)
        return (800.0, layout.total_height() + sum(self.taller.values()))
    def set_viewport_position(self, p, animate=True): self.y = p[1]
    def line_height(self): return 18.0
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def text_point(self, row, col): return row
    def folded_regions(self): return []     # folds are not the save net
    def set_read_only(self, flag): self.buf.read_only = bool(flag)
    def is_read_only(self): return self.buf.read_only
    def assign_syntax(self, syntax): pass

    def sel(self):
        # The view's own selection, kept (per view, as Sublime's is).
        selection = self.__dict__.setdefault("selection", [])

        class Selection(list):
            def clear(self): del selection[:]
            def add(self, region): selection.append(region)
        return Selection(selection)

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        UNKNOWN.add(attr)
        return lambda *a, **k: None


SWALLOWED = [False]         # the model's variant (row 155): see read_into
UNDO_IGNORES_READ_ONLY = [False]    # UNREAL option (row 191's undo arms)


def read_into(buf, name, view, data=None, ident=None):
    """Sublime's read of `name` into the buffer: the bytes, clean, the
    state the file's. Its on_load fires on a read-only buffer only for the
    buffer's FIRST read (v3.13's rule 1, diag312: a later Revert or re-read
    lands the bytes and raises nothing, 0 of 9, 0 of 9, 0 of 6); on a
    writable one, every time (bd-c). The model's variant (SWALLOWED, row
    155): a read whose bytes never stand in the buffer, because the
    Viewer's load wrote its page lines while Sublime still read -- the
    second attack's #4, plausible on a 50 MB birth, unmeasured."""
    if data is None:
        with open(name, "rb") as fh:
            data = fh.read()
        ident = savenet.identity(os.stat(name))
    if not SWALLOWED[0]:
        buf.text = data.decode("latin-1")
    buf.modified = False
    buf.state = ("read", name)
    buf.read_identity = ident
    first = not buf.reads
    buf.reads += 1
    keyed = any(other.settings().get("pdf_pane_path") for other in buf.views)
    if view is not None and view.valid and (
            first or (keyed and not buf.read_only)):
        L.on_load(view)
    elif view is not None and view.valid and not keyed:
        # A text tab's re-read: on_reload or on_revert, never on_load (P3's
        # control, NO-HEX (g), NO-GUARD (a)).
        L.on_reload(view)
    if view is not None:
        view.read_seen = True
    for other in list(buf.views):
        # A view this read is the first to reach -- a Split View clone
        # made since -- gets its on_load.
        if other.valid and not getattr(other, "read_seen", True):
            other.read_seen = True
            L.on_load(other)


def reread(buf, name, view=None):
    if buf.name != name or buf.dirty() or not os.path.isfile(name) \
            or not buf.watched():
        return
    read_into(buf, name, view)          # the reload (bd-c)


def changed_check(buf, name, view):
    if buf.name != name or not os.path.isfile(name) or not buf.watched():
        return
    if buf.state == ("read", name):
        return                          # it matches: nothing
    if buf.state is None:
        # Never read nor saved (bq-g: no box); clean, the old model's read.
        return reread(buf, name, view)
    if buf.dirty():
        CHANGED.append(os.path.basename(name))
        return
    reread(buf, name, view)


READ_MS = [20]              # how long Sublime's read of the PDF takes


WATCH_MS = 2000             # R16 (a): Sublime's watcher, ~2 s after a write


def another_program_replaces(path, source):
    """Another program replaces the PDF (os.replace: a new file), as
    pdflatex does, and Sublime's watcher looks ~2 s later: a buffer whose
    last read was another file reloads -- silently when clean, with
    "changed on disk" when dirty (box-diag; R16 (a))."""
    temp = path + ".new"
    shutil.copyfile(source, temp)
    stamp = os.path.getmtime(path) + 30
    os.utime(temp, (stamp, stamp))
    os.replace(temp, path)
    seen = set()
    for view in list(WIN.views_):
        if view.valid and view.buf.name == path and id(view.buf) not in seen:
            seen.add(id(view.buf))
            buf = view.buf
            sublime.set_timeout(lambda buf=buf, view=view:
                                watcher_check(buf, path, view), WATCH_MS)


def watcher_check(buf, name, view):
    if buf.name != name or not os.path.isfile(name) or not buf.watched():
        return
    if buf.read_identity == savenet.identity(os.stat(name)):
        return                          # it read this file: nothing
    if buf.dirty():
        CHANGED.append(os.path.basename(name))
        return
    read_into(buf, name, view)          # the silent reload (bd-c)


IN_COMMAND = [0]            # inside a TextCommand's run (rule 2)


def revert(view):
    """Sublime's Revert: the file read into the buffer when the read ends
    (READ_MS later), what was typed meanwhile discarded, the state the
    file's from then, then on_load (read_into's rule). Issued inside a
    TextCommand it reads nothing (v3.13's rule 2, diag312: ctrl+s's
    read-back came only with Sublime's own re-read, 1.50-1.64 s later --
    the retarget's check, below)."""
    buf, name = view.buf, view.buf.name
    if not name or not os.path.isfile(name) or IN_COMMAND[0]:
        return
    # The read begins now: what lands READ_MS later is the file that was
    # there when it began, and its state is that file's (R16 (a): a replace
    # 37 ms into the revert left Sublime's state the old file's).
    with open(name, "rb") as fh:
        data = fh.read()
    ident = savenet.identity(os.stat(name))

    def done():
        if not view.valid or buf.name != name:
            return
        read_into(buf, name, view, data, ident)
    sublime.set_timeout(done, READ_MS[0])


def in_command(fn, *args, **kwargs):
    """fn run as a TextCommand's run: a Revert inside it reads nothing."""
    IN_COMMAND[0] += 1
    try:
        return fn(*args, **kwargs)
    finally:
        IN_COMMAND[0] -= 1


class Widget:
    """The input panel's view: its text, and its selection as the plugin
    left it -- the caret at the end, nothing selected, as the rig read it
    (4215, a bare panel, Export's path, Print's range, Find's prompt)."""

    def __init__(self, text):
        self.text = text
        self.selection = [sublime.Region(len(text))]

    def size(self): return len(self.text)

    def sel(self):
        selection = self.selection

        class Selection(list):
            def clear(self): del selection[:]
            def add(self, region): selection.append(region)
        return Selection(selection)

    def caret_at_end(self):
        return [(r.a, r.b) for r in self.selection] == [(len(self.text),) * 2]


class Panels:
    """Sublime's input panel, one per window, as rigcheck-1017 measured it:
    a second show_input_panel calls the first one's on_cancel at once."""

    def __init__(self):
        self.up = None
        self.shown = []
        self.widgets = []           # each panel's view, in order

    def show(self, caption, on_done, on_cancel, initial=""):
        first, self.up = self.up, (caption, on_done, on_cancel)
        self.shown.append(caption)
        self.widgets.append(Widget(initial or ""))
        if first is not None and first[2]:
            first[2]()
        return self.widgets[-1]

    def answer(self, text):
        up, self.up = self.up, None
        if up:
            up[1](text)

    def cancel(self):
        up, self.up = self.up, None
        if up and up[2]:
            up[2]()


PANELS = Panels()
RESOLVED = [False]          # row 83's option: retarget resolves the name
REFUSED_EDITS = []          # pdf_pane_replace on a read-only buffer (row 71)
NEWLINES = []               # (key, value) of a status value with a newline,
#                             across every row run (row 255 (b4))
STARTS = []                 # every Viewer.start, by view id
sublime.PhantomSet = BufferPhantoms
L = None                    # the listener instance: reloads.install's
WIN = Win()
HOOKS = ["per-view"]        # or "once": the UNREAL once-per-buffer option
LOG = []                    # ("pre", name) ("write", target, ok) ("post", name)
BOXES = []                  # Sublime's "Unable to save" boxes
CHANGED = []                # Sublime's "changed on disk" boxes (box-diag)
STATUS = []                 # sublime.status_message
sublime.status_message = lambda message: (
    STATUS.append(message),
    "\n" in str(message) and NEWLINES.append(("status_message", message)))


# ------------------------------------------- v3.14's rules (design 14.23.8)
#
# Without them the model cannot show IX or X (build314 step 3):
#   * P14's failure shapes: after a failed write, where it failed decides
#     the next box (14.23.1's table); a file held by a handle that refuses
#     writes fails the write as P14 measured it, in place and atomic;
#   * Default's SaveOnFocusLost (4213, read from Default.sublime-package):
#     a deactivation of a dirty view whose file exists queues one quiet
#     save, run when the UI is free; every box and dialog deactivates the
#     view first, twice (diag312: +4303 and +4332 before one A). Whether
#     Sublime's U box does is unmeasured; it does here, the harsher guess;
#   * A1's order and R1's: on an async save the input queued meanwhile
#     runs after Sublime's write and before on_post_save (27/27); on a
#     synchronous one, after on_post_text_command; every pre has its post,
#     and a close dispatched in the gap comes after the post (R1 (a)-(e),
#     R31 (b));
#   * R5: Sublime writes in place only when every view of the buffer reads
#     atomic_save false;
#   * R29: W comes after on_post_save; its Overwrite is a new save, whose
#     pres still see the file read-only, and Sublime clears the attribute
#     after them, before its write;
#   * a fake _winapi (IX's handle, P16), and an ineffective variant: a
#     filesystem whose share modes refuse nothing. While a fake hold is
#     open, why_unwritable's open of that path fails with a sharing
#     violation (32), as P16 measured; under the ineffective one it does not;
#   * a raise out of a hook is printed, and the listeners after the
#     raising one do not run (4213's sublime_plugin.run_view_callbacks);
#     Sublime's write still comes, at the buffer's name (V310-9);
#   * UNREAL options: a close in the gap before Sublime's write (row 152's
#     second arm), never measured: every measured close came after the
#     post; and an unkeyed view's pre before the keyed view's (row 168: a
#     dragged tab, unmeasured, needs him).

DELETE, GENERIC_READ, GENERIC_WRITE = 0x00010000, 0x80000000, 0x40000000
FILE_SHARE_READ, FILE_SHARE_WRITE, FILE_SHARE_DELETE = 1, 2, 4


class SharingViolation(PermissionError):
    """An open Windows refused for another handle's share mode."""
    winerror = 32


class FakeWinapi:
    """The stdlib's _winapi as IX calls it, on a model of Windows' share
    modes: an open asking to write or delete a file is refused while a
    handle on it does not share that (P16: 0 unheld, 32 held, 0 released).
    `effective` False is a filesystem that enforces no share modes: every
    open succeeds, so IX's check does not check (P16's refute row)."""

    def __init__(self):
        self.effective = True
        self.handles = {}
        self.invalid_closes = []
        self._next = [400]

    def CreateFile(self, name, access, share, security, disposition,
                   flags, template):
        path = os.path.realpath(name)
        if not os.path.exists(path):
            raise FileNotFoundError(2, "The system cannot find the file",
                                    name)
        if self.refuses(path, access, share):
            raise SharingViolation(13, "The process cannot access the file "
                                   "because it is being used by another "
                                   "process", name)
        self._next[0] += 1
        self.handles[self._next[0]] = (path, access, share)
        return self._next[0]

    def CloseHandle(self, handle):
        if self.handles.pop(handle, None) is None:
            self.invalid_closes.append(handle)
            raise OSError(6, "The handle is invalid")

    SHARES = ((GENERIC_READ, FILE_SHARE_READ),
              (GENERIC_WRITE, FILE_SHARE_WRITE), (DELETE, FILE_SHARE_DELETE))

    def refuses(self, path, access, share=FILE_SHARE_READ | FILE_SHARE_WRITE
                | FILE_SHARE_DELETE):
        """Windows' rule: an open is refused when it asks what an open
        handle does not share, or shares less than that handle asks."""
        if not self.effective:
            return False
        for held, their_access, their_share in self.handles.values():
            if held != path:
                continue
            for want, shared in self.SHARES:
                if access & want and not their_share & shared:
                    return True
                if their_access & want and not share & shared:
                    return True
        return False

    def held(self, path):
        """Would a write of `path` be refused (Sublime's, or the open for
        update why_unwritable makes)?"""
        return self.refuses(os.path.realpath(path), GENERIC_WRITE)

    def open_handles(self, path=None):
        return [h for h, (held, _a, _s) in self.handles.items()
                if path is None or held == os.path.realpath(path)]


WINAPI = FakeWinapi()
_why_unwritable = savenet.why_unwritable


def _model_open(path, mode="r"):
    """why_unwritable's open for update, under the model's share modes --
    refused as CPython's FileIO is on Windows (the rig, batch 3 (d)): a
    PermissionError with errno 13 and NO winerror, a held file and a
    read-only one alike. (It raised SharingViolation, winerror 32, which
    Windows' open() never gives: the old false pass.)"""
    if WINAPI.held(path):
        raise PermissionError(13, "Permission denied", path)
    return open(path, mode)


def why_unwritable(path, access=os.access, opener=_model_open, create=None,
                   close=None):
    """The model's Windows (D-1): the probe through the fake _winapi's
    CreateFile, whose refusal carries the winerror, as Windows' does; off
    Windows (WINDOWS[0] False), the built-in open's path."""
    if create is None and WINDOWS[0]:
        create, close = WINAPI.CreateFile, WINAPI.CloseHandle
    return _why_unwritable(path, access, opener, create=create, close=close)



# IX's hold through the fake, while the model is Windows (WINDOWS[0]);
# off it, savenet's own answer: no hold anywhere but Windows (D-9).
WINDOWS = [True]
_hold, _holds, _release = savenet.hold, savenet.holds, savenet.release


def _hold_in_model(path, create=None):
    return _hold(path, create=create or (WINAPI.CreateFile if WINDOWS[0]
                                         else None))


def _holds_in_model(path, create=None, close=None):
    if not WINDOWS[0]:
        return _holds(path, create, close)
    return _holds(path, create or WINAPI.CreateFile,
                  close or WINAPI.CloseHandle)


_hold_for_append = savenet.hold_for_append


class _ModelHeld:
    """hold_for_append's file object in the model: the model's share-mode
    handle (read and write, sharing reading only) with the real file opened
    for update; closing it closes both (F1-iii's belt)."""

    def __init__(self, handle, path):
        self.handle, self.f = handle, open(path, "r+b", buffering=0)

    def __getattr__(self, name):
        return getattr(self.f, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.f.close()
        if self.handle is not None:
            WINAPI.CloseHandle(self.handle)
            self.handle = None


def _hold_for_append_in_model(path, create=None, wrap=None):
    if not WINDOWS[0]:
        return _hold_for_append(path, create, wrap)
    return _hold_for_append(path, create or WINAPI.CreateFile,
                            wrap or (lambda handle: _ModelHeld(handle, path)))


def _release_in_model(handle, close=None):
    return _release(handle, close or WINAPI.CloseHandle)


# 15b's probe is declined with 15b (F1-ii): savenet has no writes_denied.
# The model stays for a revert that restores 15b (row 213 must see it).
_writes_denied = getattr(savenet, "writes_denied", None)


def _writes_denied_in_model(path, create=None, close=None):
    if not WINDOWS[0]:
        return _writes_denied(path, create, close)
    return _writes_denied(path, create or WINAPI.CreateFile,
                          close or WINAPI.CloseHandle)


FOREIGN = set()             # handles another program holds (a row's)

# The own-name rule's folders (names_the_pdf, 14.23.17.18 D; row 174), on
# this POSIX filesystem. A folder that ignores case (NTFS's default, APFS,
# WSL's /mnt/c) is modelled by its other spellings: each is a symlink to
# the one entry, so it opens, and Sublime's write and mutool's go through
# it to that one file, as they would there; the folder's listing shows
# its entries alone, never a spelling (an 8.3 name included). A folder
# that will not list is a real one (no read bit). Every listing is counted.
IGNORES_CASE = set()        # folders (realpath) that ignore case
LISTED = []                 # every folder names_the_pdf listed
_names_the_pdf = savenet.names_the_pdf


def _model_scandir(folder):
    LISTED.append(folder)
    if os.path.realpath(folder) not in IGNORES_CASE:
        return os.scandir(folder)
    with os.scandir(folder) as entries:
        listed = [e for e in entries if not e.is_symlink()]

    class Listing(list):
        def __enter__(self): return self
        def __exit__(self, *exc): return False
    return Listing(listed)


def _names_in_model(name, pdf, path=os.path, scandir=None,
                    lexists=os.path.lexists):
    return _names_the_pdf(name, pdf, path=path,
                          scandir=scandir or _model_scandir, lexists=lexists)



# Spellings whose identity no stat can tell (15e; R34): NINEP's files read
# st_dev 0, as every 9p file does; UNSTATTABLE's stat raises
# PermissionError 13, as a \\wsl.localhost\...\mnt\c spelling does.
NINEP, UNSTATTABLE = set(), set()
_identity_answer = savenet.identity_answer


def _model_stat(path):
    if path in UNSTATTABLE:
        raise PermissionError(13, "Permission denied", path)
    st = os.stat(path)
    if path in NINEP or os.path.realpath(path) in NINEP:
        return types.SimpleNamespace(st_dev=0, st_ino=st.st_ino,
                                     st_size=st.st_size,
                                     st_mtime_ns=st.st_mtime_ns)
    return st


def _identity_in_model(a, b, stat=None, windows=os.name == "nt"):
    # same_identity hands its own default (os.stat) on: the model's stat
    # stands for the OS's either way; a test's own stat is kept.
    if stat is None or stat is os.stat:
        stat = _model_stat
    return _identity_answer(a, b, stat, windows)


# Every patch above on boot's generation (V._backend, sync_scheme off, the
# counted Viewer.start, why_unwritable, IX's hold through the fake, Y's
# platform gate, the own-name rule's folders, the identity's stat), and L.
reloads.install(globals())
_only_page_lines = savenet.only_page_lines   # a row may wrap it (177, 192)


def ignoring_case(folder):
    """`folder` from now on ignores case, as NTFS's default does."""
    IGNORES_CASE.add(os.path.realpath(folder))
    return folder


def spelling(path, other):
    """`other` (a name in `path`'s folder, or a folder of its parent) is
    another spelling of `path` in a folder that ignores case."""
    alias = os.path.join(os.path.dirname(path), other)
    os.symlink(os.path.basename(path), alias)
    return alias


def another_program(path, writes=False):
    """Another program has the file open: reading, sharing reading only (a
    viewer's lock: IX can still hold it), or writing (IX cannot)."""
    handle = WINAPI.CreateFile(
        path, GENERIC_READ | (GENERIC_WRITE if writes else 0),
        FILE_SHARE_READ | (FILE_SHARE_WRITE if writes else 0), 0, 3, 0, 0)
    FOREIGN.add(handle)
    return handle


def ours():
    """The handles open on the fake that no row opened: PdfPane's holds."""
    return [h for h in WINAPI.handles if h not in FOREIGN]

FOCUS_LOST = [False]        # his save_on_focus_lost
ATOMIC = [False]            # his global atomic_save (4213's default unknown)
SOFL_PREF = [None]          # his Preferences' save_on_focus_lost (Call 21's
#                             "inherited"); None: not set there
W_ANSWER = ["abbrechen"]    # the write-protected box: or "overwrite"
CLOSE_BEFORE_POST = [False]  # UNREAL option (row 152's second arm)
CLONE_FIRST = [False]       # UNREAL option (row 168): the clone's pre first
PROMPTS = []                # (box, file): S, D, A (Save As dialog), W
QUEUED = []                 # Default's queued quiet saves, by view
DURING = []                 # input queued while a save runs (A1)
AFTER_POST = []             # what a save's posts let through (R1)
EARLY = []                  # UNREAL: what runs after the pres, before the write
RAISED = []                 # (hook, view id): a raise Sublime printed
CASCADE_CAP = 40            # the model's 30 s: queued saves run at most
CASCADES = []               # a row whose queue hit the cap


class Recorder:
    """A listener after PdfPane's (as SublimeLinter is): what it was
    called with, and whatever a model check plants in it."""

    def __init__(self):
        self.seen = []
        self.plant = {}

    def __getattr__(self, hook):
        if not hook.startswith("on_"):
            raise AttributeError(hook)

        def called(view):
            self.seen.append((hook, view.id()))
            if hook in self.plant:
                self.plant[hook](view)
        return called


OTHER = Recorder()


def hook(view, name):
    """One view callback, as 4213's run_view_callbacks runs it: PdfPane's
    listener, then the others. A raise is printed, and the listeners after
    it do not run."""
    try:
        getattr(L, name)(view)
    except Exception:
        RAISED.append((name, view.id()))
        traceback.print_exc()
        return
    getattr(OTHER, name)(view)


def atomic(buf):
    """R5: in place only when every view of the buffer reads atomic_save
    false (a view's setting, else his global one: ViewSettings)."""
    return not all(v.settings().get("atomic_save") is False
                   for v in buf.live())


TEMPS = [0]
# What Sublime's write of a buffer's text is, in bytes: latin-1 by default;
# a row plants the encoding, line ending or trim it models (SHAPE), a write
# that fails part way at a target (PARTIAL: Sublime's failed in-place write
# leaves a prefix, F9), or bytes a third party adds just after it
# (AFTER_WRITE). WRITTEN records what each target was given and PRIOR what
# it held before the save, for row 176's oracle (never only_page_lines).
SHAPE = [None]
PARTIAL = set()
AFTER_WRITE = []
WRITTEN = {}
PRIOR = {}
TEXTS = []                  # (where, the buffer's text) of every write tried
HEX_DIGITS = set("0123456789abcdefABCDEF \t\r\n")


def encoded(text):
    return SHAPE[0](text) if SHAPE[0] else text.encode("latin-1")


def write_file(target, text, in_place=True):
    """Sublime's write of the buffer. None when written, else where it
    failed, which decides the next box (14.23.1's table, P14):
    "missing" (no folder there: the T-child), "folder" (an existing path
    that is not a file it can write: VII's folder), "held" (a handle that
    refuses writes), "read-only" (the attribute: W comes), "denied"."""
    folder = os.path.dirname(target) if target else ""
    if not target or not os.path.isdir(folder):
        return "missing"
    if os.path.isdir(target):
        return "folder"
    exists = os.path.isfile(target)
    if not in_place:
        # atomic_save: a temp file beside the target, moved over it.
        TEMPS[0] += 1
        temp = os.path.join(folder, ".subl%04x.tmp" % TEMPS[0])
        try:
            with open(temp, "wb") as fh:
                fh.write(encoded(text))
        except OSError:
            return "denied"
        if exists and WINAPI.refuses(os.path.realpath(target), DELETE):
            # MoveFileEx onto a held file fails. Read-only, Sublime skips
            # W and LEAVES its temp file (P14's refuted arm, 16/16);
            # writable, U only and nothing left.
            if os.access(target, os.W_OK):
                os.remove(temp)
            return "held"
        if exists and not os.access(target, os.W_OK):
            os.remove(temp)             # the unheld control: W, then U
            return "read-only"
        os.replace(temp, target)
        return None
    if exists and not os.access(target, os.W_OK):
        return "read-only"              # before the hold: P14's W then U
    if exists and WINAPI.held(target):
        return "held"
    data = encoded(text)
    try:
        with open(target, "wb") as fh:
            if target in PARTIAL:
                fh.write(data[:len(data) // 2])
                WRITTEN[target] = data
                return "denied"
            fh.write(data)
    except OSError:
        return "denied"
    WRITTEN[target] = data
    return None


def prompt(box, name, view):
    """A box or dialog of Sublime's comes up: it takes focus first."""
    PROMPTS.append((box, os.path.basename(name or "")))
    deactivate(view)


def deactivate(view):
    """on_deactivated_async, twice per box (diag312), and Default's
    SaveOnFocusLost: a dirty view whose file exists queues a quiet save.
    In the declined-reload rule's world (rows 300+), a box of Sublime's
    instead (world_box)."""
    if WORLD[0]:
        return world_box(view)
    for _ in range(2):
        name = view.file_name() if view.valid else None
        if FOCUS_LOST[0] and name and view.is_dirty() \
                and os.path.exists(name):
            QUEUED.append(view)


RUNNING = [False]


def run_queued():
    """Default's queued saves, when the UI is free: save {"quiet": true,
    "async": true}. After a save that failed at a path that does not exist,
    on a buffer Sublime holds a file state for, the next one opens the
    Save As dialog and runs no hook (link 1: diag312 F1, P10, rcp (c));
    escaped."""
    if RUNNING[0]:
        return
    RUNNING[0] = True
    try:
        ran = 0
        while QUEUED:
            view = QUEUED.pop(0)
            ran += 1
            if ran > CASCADE_CAP:
                CASCADES.append(ran)
                del QUEUED[:]
                break
            if not view.valid:
                continue
            if view.buf.save_as_next:
                view.buf.save_as_next = False
                prompt("A", view.buf.name, view)
                continue
            save_buffer(view.buf, origin=view, quiet=True)
    finally:
        RUNNING[0] = False


def during(fn):
    """fn is input he gives while the next save runs (A1)."""
    DURING.append(fn)


def run_during():
    while DURING:
        DURING.pop(0)()


def close_in_gap(view, answer="ja"):
    """ctrl+w pressed during the next save: its command hook in the gap,
    the close itself after the save's posts (R1 (a): on_pre_close 120-330
    ms after the post); or, under the UNREAL option, the whole close before
    Sublime's write."""
    if CLOSE_BEFORE_POST[0]:
        EARLY.append(lambda: close(view, answer))
        return

    def press():
        L.on_window_command(view.win, "close", {})
        AFTER_POST.append(lambda: close(view, answer, dispatched=True))
    during(press)


def nested_save(view, post_first=False):
    """A save of `view`'s buffer started inside the next save's gap -- as
    Default's queued quiet save would, if one ever began before the outer
    post (R13, unmeasured): its pres in the gap; its write and posts
    before the outer posts, or with `post_first` after them."""
    def inner():
        buf = view.buf
        LOG.append(("pre", os.path.basename(buf.name or "")))
        views = buf.hooked()
        for each in views:
            hook(each, "on_pre_save")

        def rest():
            at = buf.name
            failed = write_file(at, buf.text, in_place=not atomic(buf))
            LOG.append(("write", at, failed is None))
            if failed is None:
                buf.modified = False
            for each in views:
                LOG.append(("post", os.path.basename(buf.name or "")))
                hook(each, "on_post_save")
            NESTED.append(failed is None)
        if post_first:
            AFTER_POST.append(rest)
        else:
            rest()
    during(inner)


NESTED = []                 # each nested save's outcome


def save_buffer(buf, origin=None, after_first_pre=None, gap=None,
                withhold_post=False, sync=False, quiet=False, clear=None):
    """Sublime's save of one buffer. True if written.

    `sync`: run with no arguments, its posts inside its command (ctrl+s's);
    otherwise async, and the input queued meanwhile runs between the write
    and the posts (A1). `quiet`: Default's queued save and the close's own
    promptless one: no box. `clear`: W's Overwrite, which clears the
    read-only attribute of that file after the pres (R29)."""
    # Its box names the file the save was asked for: the document for a
    # refused save, the target for a refused Save As (V312-6).
    asked = buf.name
    views = buf.hooked() if HOOKS[0] == "per-view" or origin is None \
        else [origin]
    if CLONE_FIRST[0]:
        views = views[::-1]             # UNREAL (row 168)
    for view in views:
        LOG.append(("pre", os.path.basename(buf.name or "")))
        hook(view, "on_pre_save")
    if after_first_pre is not None:
        after_first_pre()
    while EARLY:
        EARLY.pop(0)()
    if gap is not None:
        run_for(gap)                    # UNREAL: the loop runs in the gap
    if clear is not None:
        writable(clear)
    at = buf.name
    if getattr(buf, "hexadecimal", False) and set(buf.text) - HEX_DIGITS:
        # R37 (3/3): a Hexadecimal-loaded buffer holding a character that is
        # not a hex digit: Sublime's modal box, then its UTF-8 fallback.
        PROMPTS.append(("X", os.path.basename(at or "")))
    if at not in PRIOR:
        PRIOR[at] = read(at) if at and os.path.isfile(at) else None
    TEXTS.append((at, buf.text))
    failed = write_file(at, buf.text, in_place=not atomic(buf))
    ok = failed is None
    LOG.append(("write", at, ok))
    for after in AFTER_WRITE:
        after(at)
    if ok:
        buf.state = ("saved", at)
    elif buf.state is None or buf.state[0] == "failed":
        # A failed save leaves no state that matches on a buffer Sublime
        # never read (box-diag bq-i, bd-0); a read buffer keeps its own
        # (bt-i, measured for text).
        buf.state = ("failed", at)
    if ok:
        buf.modified = False
    else:
        buf.failed = failed
        if failed == "missing" and buf.has_state():
            buf.save_as_next = True     # link 1
    if not sync:
        run_during()
    if not withhold_post:
        # Every pre has its post (R1, 15/15; section 3, 109 runs), a view
        # closed meanwhile's too (P18's inference, v313rig's logs).
        for view in views:
            LOG.append(("post", os.path.basename(buf.name or "")))
            hook(view, "on_post_save")
    while AFTER_POST:
        AFTER_POST.pop(0)()
    if not ok and failed == "folder" and buf.has_state() and buf.watched():
        CHANGED.append(os.path.basename(asked))   # P8: C after U, or alone
    if not ok and not quiet:
        box_at = origin if origin is not None else views[0]
        if failed == "read-only":
            # W after the post (R1 (d)), then U at its Abbrechen; Overwrite
            # is a new save (R29).
            prompt("W", asked, box_at)
            if W_ANSWER[0] == "overwrite":
                return save_buffer(buf, origin=origin, sync=sync, clear=at)
        BOXES.append(asked)
        deactivate(box_at)
    if not NO_DRAIN[0]:
        sublime.drain()
        run_queued()
    return ok


NO_DRAIN = [False]          # a save served for the async thread: its timers
#                             run once the async thread has its answer


def menu_save(view, **kwargs):
    """File > Save: reaches no command hook."""
    return save_buffer(view.buf, origin=view, **kwargs)


def ctrl_s(view):
    """ctrl+s. In a view carrying pdf_pane_view (a keyed tab, or a Split View
    clone of one), PdfPane's binding: it reaches on_text_command, and its
    own save reaches no hook."""
    if view.settings().get("pdf_pane_view"):
        L.on_text_command(view, "pdf_pane_refuse_save", {})
        in_command(P.PdfPaneRefuseSaveCommand(view).run, None)
        L.on_post_text_command(view, "pdf_pane_refuse_save", {})
        run_during()                    # A1: after on_post_text_command
        sublime.drain()
        return
    instead = L.on_text_command(view, "save", {})
    if instead is None:
        save_buffer(view.buf, origin=view, sync=True)
    elif instead[0] == "pdf_pane_refuse_save":
        in_command(P.PdfPaneRefuseSaveCommand(view).run, None)
    sublime.drain()


def key(view, command="move"):
    """Any key he presses: a text command hook in the view's window."""
    L.on_text_command(view, command, {"by": "lines", "forward": True})


def close(view, answer="ja", command="close", dispatched=False):
    """ctrl+w ("close"), or the tab's x (None: no command hook at all).
    `dispatched`: its command hook ran already (close_in_gap)."""
    win, buf = view.win, view.buf
    if command and not dispatched:
        L.on_window_command(win, command, {})
    posted = [False]

    def post_window():
        if command and not posted[0]:
            posted[0] = True
            L.on_post_window_command(win, command, {})
    if buf.dirty():
        if FOCUS_LOST[0]:
            goes = promptless(view, answer, post_window)
        elif answer == "abbrechen":
            goes = False
        else:
            goes = answer == "nein" or save_buffer(
                buf, origin=view, after_first_pre=post_window)
        if not goes:
            post_window()
            run_queued()
            return "stayed"
    post_window()
    LOG.append(("close", os.path.basename(buf.name or "")))
    L.on_pre_close(view)
    view.valid = False
    sublime.drain()
    run_queued()
    return "closed"


def promptless(view, answer, post_window):
    """save_on_focus_lost's close (A2, P9, P14, diag312 F1): no "Save
    Changes?" first; the core saves at once, with no box. A file that is
    gone is not saved: D, and the close stays (A2). A failed save asks by
    where it failed (14.23.1's table): a path that does not exist, on a
    buffer with a file state, D, which no key answers before the queued
    saves come (diag312, R31 (d)); any other failure S, answered `answer`
    ("ja": the save again, with its box; "nein": closed, the edit dropped;
    else Escape: the close stays). True if the close goes on."""
    buf = view.buf
    if not buf.name or not os.path.exists(buf.name):
        prompt("D", buf.name, view)
        return False
    if save_buffer(buf, origin=view, after_first_pre=post_window,
                   quiet=True):
        return True
    if buf.failed == "missing" and buf.has_state():
        prompt("D", buf.name, view)
        return False
    prompt("S", buf.name, view)
    if answer == "nein":
        return True
    if answer == "ja":
        return save_buffer(buf, origin=view)
    return False


BETWEEN = []                # what fires between the buffers of a close


def close_all(win, command, answer="ja"):
    """A window close or an exit (hot exit off), or Save All with
    command "save_all" (which closes nothing). Command None: the window's
    close button, the last window's or Quick Switch Project, which reach no
    command hook (r38, v39rig V1, v310rig V310-9)."""
    if command:
        L.on_window_command(win, command, {})
    # A close asks the active tab first; Save All goes in tab order.
    order = []
    first_asked = [] if command == "save_all" else [win.active]
    for view in first_asked + win.views():
        if view is not None and view.valid \
                and view.buf not in [o.buf for o in order]:
            order.append(view)
    posted = [False]

    def post_window():
        if command and not posted[0]:
            posted[0] = True
            L.on_post_window_command(win, command, {})
    first = True
    for view in order:
        if not view.buf.dirty():
            continue
        if not first:
            for between in BETWEEN:
                between(view)
        if FOCUS_LOST[0] and command != "save_all":
            first = False
            if not promptless(view, answer, post_window):
                post_window()
                run_queued()
                return False
            continue
        if command != "save_all":
            if answer == "abbrechen":
                post_window()
                return False
            if answer == "nein":
                continue
        first = False
        if not save_buffer(view.buf, origin=view, after_first_pre=post_window):
            post_window()
            return False
    post_window()
    if command != "save_all":
        for view in win.views():
            L.on_pre_close(view)
            view.valid = False
    sublime.drain()
    run_queued()
    return True


def save_all_by_api(win):
    """A plugin's window.run_command("save_all"): no command hook."""
    real = L.on_window_command, L.on_post_window_command
    L.on_window_command = lambda *a, **k: None
    L.on_post_window_command = lambda *a, **k: None
    try:
        return close_all(win, "save_all")
    finally:
        L.on_window_command, L.on_post_window_command = real


def run_for(ms):
    """The editor's loop for `ms` of its clock: zero-delay work, then each
    timer as it comes due, in order."""
    end = sublime._now[0] + ms
    for _ in range(200000):
        sublime.drain()
        due = [t for t in sublime._delayed if t[0] <= end]
        if not due:
            break
        timer = min(due)
        sublime._delayed.remove(timer)
        sublime._now[0] = max(sublime._now[0], timer[0])
        timer[2]()
    sublime._now[0] = end
    sublime.drain()


def wait_for(predicate, seconds=30):
    deadline = time.time() + seconds
    while time.time() < deadline:
        sublime.drain()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


# ---------------------------------------------------------------- fixtures

def folder():
    return tempfile.mkdtemp(prefix="a case ", dir=ROOT)


def copy_of(name, source=FIXTURE):
    path = os.path.join(folder(), name)
    shutil.copy(source, path)
    return path


def open_tab(path, loaded=True, win=None):
    """A PdfPane tab, opened the way the package opens one."""
    win = win or WIN
    V._open_pdf(win, path, False, None)
    view = win.find_open_file(path)
    if view is None:
        raise RuntimeError("no tab opened for %s" % path)
    viewer = V.for_view(view)
    if loaded:
        if not wait_for(lambda: viewer.layout is not None):
            raise RuntimeError("load: " + path)
        run_for(1500)                   # the open's re-read, and the repair
    return view, viewer


def text_tab(path, text="edited\n", win=None):
    with open(path, "w") as fh:
        fh.write("original\n")
    buf = Buf(path, text, modified=True, scratch=False)
    buf.state = ("read", path)          # Sublime loaded it
    return View(buf, win or WIN)


def clone(view):
    """File > New View into File: the same buffer, no keys."""
    return View(view.buf, view.win)


def mark(viewer):
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [(72.0, 72.0, 200.0, 90.0)], "", V.HIGHLIGHT_COLOUR))


ELSEWHERE = (300.0, 400.0, 340.0, 412.0)   # a word mark() does not cover


def open_note(view, viewer, annot=None, page=0):
    """The note's panel opened from `view` (PdfPaneNoteHereCommand.run),
    on bare paper of `page` or over `annot`. Its hit-test is not the save
    net, so the command is handed its target."""
    command = P.PdfPaneNoteHereCommand(view)
    command._target = lambda event: (viewer, annot, page, ELSEWHERE[0],
                                     ELSEWHERE[1])
    command.run(None, {"x": 0.0, "y": 0.0})
    return command


def annots(path):
    try:
        return len(REAL.annotations(path))
    except Exception:
        return -1


def is_pdf(path):
    try:
        with open(path, "rb") as fh:
            if not fh.read(5).startswith(b"%PDF"):
                return False
        return len(REAL.geometry(path)) == 70
    except Exception:
        return False


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def read_only(path):
    os.chmod(path, stat.S_IRUSR | stat.S_IRGRP)


def writable(path):
    os.chmod(path, 0o644)


def line(view):
    return view.get_status("pdfpane_save")


def unwritten(view):
    viewer = V.for_view(view)
    held = len(viewer.pending) if viewer is not None else 0
    return max(held, len(view.settings().get("pdf_pane_pending") or []))


def lost(view, path, before):
    """The buffer is gone and its mark never reached the file."""
    return not view.buf.live() and annots(path) == before


def wrote_over(path):
    """Did a write of Sublime's land on `path`? A refusal under IX tries
    the PDF itself, and fails there (v3.14)."""
    return any(entry[0] == "write" and entry[1] == path and entry[2]
               for entry in LOG)


# Sublime 4213's Default/rename.py, RenameFileCommand.run, line by line.
def palette_rename(window, new_name):
    view = window.active_view()
    old = view.file_name()
    if old is None:
        view.set_name(new_name)
    else:
        branch, leaf = os.path.split(old)
        new = os.path.join(branch, new_name)
        if new == old:
            return
        try:
            if os.path.isfile(new) and not _is_case_change(old, new):
                raise OSError("File already exists")
            os.rename(old, new)
            if view:
                view.retarget(new)
        except OSError as e:
            STATUS.append("Unable to rename: " + str(e))


# Sublime 4213's Default/side_bar.py, RenamePathCommand.on_done, line by line.
def side_bar_rename(window, old, branch, leaf):
    new = os.path.join(branch, leaf)
    if new == old:
        return
    try:
        if os.path.isfile(new) and not _is_case_change(old, new):
            raise OSError("File already exists")
        os.rename(old, new)
        v = window.find_open_file(old)
        if v:
            v.retarget(new)
    except OSError as e:
        STATUS.append("Unable to rename: " + str(e))


def _is_case_change(old, new):
    if old.lower() != new.lower():
        return False
    if os.stat(old).st_ino != os.stat(new).st_ino:
        return False
    return True


def reset():
    world_off()
    del BOX_LOG[:]
    # A row that left the live generation stopped would run the next rows
    # on a generation whose every timer does nothing (SUB+ G-7): raised by
    # hand, never an assert.
    if V.sublime.retired:
        raise RuntimeError("reset: the live generation is retired -- a row "
                           "stopped it without a reload after")
    for viewer in list(V.VIEWERS.values()):
        try:
            viewer.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    V._SHARED.clear()
    V._ticking = False
    for table in ("_diverted", "_saving_as", "_closing",
                  "_holds"):
        if hasattr(L, table):
            getattr(L, table).clear()
    for queue in (sublime._pending, sublime._delayed, sublime._errors, LOG,
                  BOXES, STATUS, BETWEEN, CHANGED):
        del queue[:]
    for view in WIN.views_:
        view.valid = False
    WIN.views_[:] = []
    WIN.active = None
    sublime._windows[:] = [WIN]
    BACKEND.gate.set()
    BACKEND.geometry_fails = False
    BACKEND.write_fails = None
    BACKEND.during_write = None
    for table in ("_tried", "_locked", "_failed_at"):
        if hasattr(V, table):
            getattr(V, table).clear()
    PANELS.__init__()
    for table in ("_SLOT", "_CHECKING"):        # pwfocus's asks
        if hasattr(P, table):
            getattr(P, table).clear()
    if hasattr(P, "_declined"):
        P._declined = None
    for window in sublime._windows:
        window.other_panel = window.front_sheet = None
    if hasattr(P, "findui"):
        P.findui._FOCUS.clear()
    RESOLVED[0] = False
    RFOC_PREF[0] = True
    READ_MS[0] = 20
    for handle in list(WINAPI.handles):
        WINAPI.CloseHandle(handle)
    WINAPI.__init__()
    FOREIGN.clear()
    WINDOWS[0] = True
    for queue in (PROMPTS, QUEUED, DURING, AFTER_POST, EARLY, RAISED,
                  CASCADES, NESTED, OTHER.seen):
        del queue[:]
    OTHER.plant.clear()
    FOCUS_LOST[0] = ATOMIC[0] = CLOSE_BEFORE_POST[0] = False
    CLONE_FIRST[0] = SWALLOWED[0] = UNDO_IGNORES_READ_ONLY[0] = False
    W_ANSWER[0] = "abbrechen"
    V._reading.clear()
    V.SAVES.clear()
    del STARTS[:]
    V.CLOSED.clear()
    IGNORES_CASE.clear()
    NINEP.clear()
    UNSTATTABLE.clear()
    del LISTED[:]
    SHAPE[0] = None
    PARTIAL.clear()
    del AFTER_WRITE[:]
    WRITTEN.clear()
    PRIOR.clear()
    del TEXTS[:]
    savenet.only_page_lines = _only_page_lines
    # C-4 keeps a Save As copy that did not go over (X-COPY-LEAK): each row
    # checks its own, and none outlives it into the next row's listing.
    for name in os.listdir(TEMP):
        if name.startswith("pdfpane-saveas-"):
            os.unlink(os.path.join(TEMP, name))


def sentinel(row):
    """Row 33, after every row: nothing is left named at the refusal path
    or a decoy, the refusal path's folder was never made, no decoy is left
    behind, no hold of PdfPane's is open (v3.14), and no temp file of an
    atomic save is left beside a file (P14's refuted arm; IX's precondition,
    step 9a)."""
    stuck = []
    beside = []
    for here, _dirs, names in os.walk(ROOT):
        for name in names:
            if name.startswith(".subl") and name.endswith(".tmp"):
                beside.append(name)
                os.remove(os.path.join(here, name))
    for window in sublime._windows:
        for view in window.views_:
            name = view.file_name() or ""
            if view.valid and (REFUSAL_FOLDER in name
                               or os.path.realpath(REFUSAL_FOLDER) in name
                               or os.path.basename(name).startswith(
                                   "pdfpane-save-")):
                stuck.append(os.path.basename(name))
    left = [n for n in os.listdir(TEMP) if n.startswith("pdfpane-save-")]
    for name in left:
        os.remove(os.path.join(TEMP, name))
    run_for(2500)                       # every retarget's check has run
    check("row 140 after row %s: [model of box-diag] no \"changed on disk\" "
          "box" % row, not CHANGED, repr(CHANGED))
    check("[model] after row %s: no hook raised, no cascade cut at the cap"
          % row, not RAISED and not CASCADES, repr((RAISED, CASCADES)))
    held = ours()
    check("row 33 after row %s: no buffer at the refusal path or a decoy, "
          "no refusal folder, no decoy left, no hold open, no temp file "
          "beside a file" % row,
          not stuck and not os.path.exists(REFUSAL_FOLDER) and not left
          and not held and not beside,
          "stuck=%s folder=%s left=%s holds=%s beside=%s" % (
              stuck, os.path.exists(REFUSAL_FOLDER), left, held, beside))


def control():
    """In every row: a plain tab whose mark ctrl+s writes, once."""
    path = copy_of("control.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    ctrl_s(view)
    ok = annots(path) == before + 1 and is_pdf(path) and not viewer.pending
    view.valid = False
    viewer.close()
    del LOG[:]
    return ok


ROWS = {}
#: (route, unload order) runs of a row that models a plugin reload: a row
#: that runs each takes them as arguments. Each run of such a row is its
#: own run: reset() before it, and the sentinel after it.
ORDERS = [("vouched", "314"), ("vouched", "33")]
BOTH = ORDERS + [("off/on", "314"), ("off/on", "33")]


def row(number, runs=None):
    """A row registered under its number; a number taken twice is refused
    at import, so a row can never replace another in silence."""
    if number in ROWS:
        raise ValueError("savenet_probe: row %r is defined twice" % (number,))

    def register(fn):
        ROWS[number] = (fn, runs)
        return fn
    return register


def reloaded(number, route, order):
    """A plugin reload by a real route (tools/harness/reloads.py: boot.py
    through the model of Sublime's loader), in an unload order: the probe's
    patches on the new generation, its deferred work run, and a check that
    the rest of the row runs on it."""
    old = id(V)
    reloads.ROUTES[route](order)
    sublime.drain()
    check("row %s: the rest on the new generation (%s, the %s order)"
          % (number, route, order),
          V is sys.modules["PdfPane.core.viewer"] and id(V) != old
          and savenet.hold is _hold_in_model)


# ------------------------------------------------------------- S2: rename

@row(1)
def _():
    path = copy_of("thesis.pdf")
    original = read(path)
    view, viewer = open_tab(path)
    palette_rename(WIN, "thesis final.pdf")
    new = os.path.join(os.path.dirname(path), "thesis final.pdf")
    menu_save(view)
    check("row 1: File: Rename File, File > Save: the renamed PDF intact",
          read(new) == original, "%d bytes" % len(read(new)))
    check("row 1: followed: pdf_pane_path and the caption are the new name",
          view.settings().get("pdf_pane_path") == new
          and view.name() == "thesis final.pdf",
          "%r %r" % (view.settings().get("pdf_pane_path"), view.name()))


@row(2)
def _():
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    palette_rename(WIN, "thesis final.pdf")
    new = os.path.join(os.path.dirname(path), "thesis final.pdf")
    mark(viewer)
    ctrl_s(view)
    check("row 2: rename, a mark, ctrl+s: +1 annotation in the renamed file",
          annots(new) == before + 1 and is_pdf(new),
          "%d -> %d" % (before, annots(new)))
    check("row 2: pending 0, no save-net line",
          unwritten(view) == 0 and not line(view), repr(line(view)))


@row(3)
def _():
    path = copy_of("thesis.pdf")
    original = read(path)
    view, viewer = open_tab(path)
    branch, leaf = os.path.split(path)
    side_bar_rename(WIN, path, branch, "thesis final.pdf")
    new = os.path.join(branch, "thesis final.pdf")
    menu_save(view)
    check("row 3: the side bar's Rename, File > Save: intact, followed",
          read(new) == original
          and view.settings().get("pdf_pane_path") == new,
          "%d bytes, %r" % (len(read(new)),
                            view.settings().get("pdf_pane_path")))


@row(4)
def _():
    path = copy_of("thesis.pdf")
    original = read(path)
    BACKEND.gate.clear()
    view, viewer = open_tab(path, loaded=False)
    palette_rename(WIN, "thesis final.pdf")
    new = os.path.join(os.path.dirname(path), "thesis final.pdf")
    menu_save(view)
    loading = viewer.layout is None
    BACKEND.gate.set()
    check("row 4: renamed while loading, File > Save: followed, intact",
          loading and read(new) == original
          and view.settings().get("pdf_pane_path") == new,
          "loading=%s %d bytes" % (loading, len(read(new))))
    wait_for(lambda: viewer.layout is not None)


@row(5)
def _():
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    ctrl_s(view)
    run_for(1500)
    written = read(path)
    palette_rename(WIN, "thesis final.pdf")
    new = os.path.join(os.path.dirname(path), "thesis final.pdf")
    menu_save(view)
    check("row 5: a mark written by ctrl+s, then rename, File > Save: "
          "followed, intact", read(new) == written
          and view.settings().get("pdf_pane_path") == new,
          "%d bytes" % len(read(new)))


@row(6)
def _():
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    # A LaTeX rebuild: the file rewritten in place, newer. poll() claims it
    # and starts the reload, whose answer is held at the gate -- the rename
    # and the save come before it lands.
    with open(path, "ab") as fh:
        fh.write(b"\n% rebuilt\n%%EOF\n")
    later = os.stat(path).st_mtime_ns + 5 * 10 ** 9
    os.utime(path, ns=(later, later))
    BACKEND.gate.clear()
    viewer.last_stat = 0.0              # poll's own cadence is real time
    run_for(300)
    # poll's tick decided it: the reload began (the declined-reload rule
    # claims at the reload's read, never before it).
    claimed = viewer.disk[0] == "reloading"
    rebuilt = read(path)
    palette_rename(WIN, "thesis final.pdf")
    new = os.path.join(os.path.dirname(path), "thesis final.pdf")
    menu_save(view)
    BACKEND.gate.set()
    check("row 6: a rewrite poll claims, then rename, File > Save: "
          "followed, intact", claimed and read(new) == rebuilt
          and view.settings().get("pdf_pane_path") == new,
          "claimed=%s %d bytes" % (claimed, len(read(new))))
    wait_for(lambda: viewer.layout is not None)


@row(7)
def _():
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    new = os.path.join(os.path.dirname(path), "thesis new.pdf")
    shutil.copy(SMALL, new)             # its own inode, the document still there
    size = os.path.getsize(path)
    with open(new, "ab") as fh:
        fh.write(b"%" * (size - os.path.getsize(new)))
    st = os.stat(path)
    os.utime(new, ns=(st.st_atime_ns, st.st_mtime_ns))
    alike = (os.path.getsize(new) == size
             and os.stat(new).st_mtime_ns == st.st_mtime_ns
             and os.stat(new).st_ino != st.st_ino)
    os.remove(path)
    view.retarget(new)
    menu_save(view)
    check("row 7: a different file of the same size and mtime at the new "
          "name: not followed", alike
          and view.settings().get("pdf_pane_path") == path,
          "alike=%s path=%r" % (alike, view.settings().get("pdf_pane_path")))
    check("row 7: today's Save As path ran instead",
          any("could not write" in m or "saved as" in m for m in STATUS),
          repr(STATUS[-1:]))


# --------------------------------------------------------- S1: divert first

@row(8)
def _():
    path = copy_of("big.pdf")
    original = read(path)
    view, viewer = open_tab(path)
    out = capture(lambda: menu_save(view))
    check("row 8: over the (lowered) limit, File > Save: diverted, intact",
          read(path) == original and not wrote_over(path))
    check("row 8: no snapshot of a plain save (C-8, the belt out), so no "
          "line about its size", "too large to snapshot" not in out
          and not any("too large" in m for m in STATUS),
          repr([m for m in STATUS if "large" in m]))


@row(9)
def _():
    path = copy_of("gone.pdf")
    view, viewer = open_tab(path)
    os.remove(path)
    menu_save(view)
    check("row 9: the document deleted, File > Save: nothing at its path",
          not os.path.exists(path))


@row(10)
def _():
    path = copy_of("big.pdf")
    original = read(path)
    view, viewer = open_tab(path)
    menu_save(view)                     # its timer is due in 5 s
    run_for(4990)
    menu_save(view, gap=20)             # and comes due in this save's gap
    run_for(6000)
    check("row 10: UNREAL option, the first timer due inside the second "
          "save's gap: intact", read(path) == original
          and not wrote_over(path))


@row(11)
def _():
    path = copy_of("big.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    real = viewer.flush_pending

    def slow(*args, **kwargs):
        sublime._now[0] += 6000         # a flush longer than the timer
        return real(*args, **kwargs)
    viewer.flush_pending = slow
    menu_save(view, gap=0)              # the loop runs before the write
    viewer.flush_pending = real
    run_for(6000)
    check("row 11: UNREAL option, a flush longer than the timer: the write "
          "lands in the decoy, the mark is written",
          not wrote_over(path) and is_pdf(path)
          and annots(path) == before + 1,
          "%d -> %d" % (before, annots(path)))


@row(12)
def _():
    # v3.14 (14.23.5): no timer. With on_post_save withheld (UNREAL), time
    # moves nothing: after 6 s the buffer still names the decoy, or the
    # T-child for a refusal, and its marks are held. The late post finishes
    # the save: the document's name back, nothing left. Before v3.14 a 5 s
    # timer put the name back on its own.
    results = {}
    for kind in ("diverted", "refused"):
        reset()
        path = copy_of("withheld %s.pdf" % kind)
        view, viewer = open_tab(path)
        mark(viewer)
        if kind == "refused":
            read_only(path)
            WINDOWS[0] = False          # the T-child: IX does not hold here
        menu_save(view, withhold_post=True)
        run_for(6000)
        still = view.file_name() != path and V.reading_back(view)
        L.on_post_save(view)            # the post, late
        sublime.drain()
        results[kind] = (still, view.file_name() == path,
                         not V.saving(view))
        writable(path)
    check("row 12: UNREAL option, on_post_save withheld: no timer moves the "
          "buffer; the late post finishes the save (diverted and refused)",
          all(all(r) for r in results.values()), repr(results))


def _():
    results = {}
    for kind in ("diverted", "refused"):
        if kind == "refused":
            reset()
        path = copy_of("withheld %s.pdf" % kind)
        view, viewer = open_tab(path)
        mark(viewer)
        if kind == "refused":
            read_only(path)
            WINDOWS[0] = False          # the T-child: IX does not hold here
            L.on_window_command(WIN, "close", {})
        menu_save(view, withhold_post=True)
        during = view.file_name() != path
        run_for(6000)
        results[kind] = (during, view.file_name() == path)
        writable(path)
    check("row 12: UNREAL option, on_post_save withheld: after the timer the "
          "buffer names the document (diverted and refused)",
          all(during and back for during, back in results.values()),
          repr(results))


# ------------------------------------------------------ S4: the clone's heir

def t6(before_load):
    path = copy_of("t6.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    heir = clone(view)
    if before_load:
        BACKEND.gate.clear()
    first = close(view, "nein")
    sublime.drain()
    if not before_load:
        wait_for(lambda: V.for_view(heir) is not None
                 and V.for_view(heir).layout is not None)
    second = close(heir, "ja")
    return path, heir, before, first, second


@row(13)
def _():
    path, heir, before, first, second = t6(before_load=False)
    check("row 13: T6, Nein on the original, ctrl+w on the clone, Ja after "
          "its load: written once, PDF valid",
          first == "closed" and second == "closed"
          and annots(path) == before + 1 and is_pdf(path),
          "%s/%s %d -> %d" % (first, second, before, annots(path)))


@row(14)
def _():
    path, heir, before, first, second = t6(before_load=True)
    refused = (second == "stayed" and heir.is_dirty()
               and len(heir.settings().get("pdf_pane_pending") or []) == 1
               and "has not finished loading" in line(heir))
    BACKEND.gate.set()
    wait_for(lambda: V.for_view(heir) is not None
             and V.for_view(heir).layout is not None)
    key(heir)
    ctrl_s(heir)
    check("row 14: T6 with Ja before the load: refused \"loading\", dirty, "
          "the mark in the mirror", refused,
          "%s dirty=%s %r" % (second, heir.is_dirty(), line(heir)))
    check("row 14: after the load ctrl+s writes it",
          annots(path) == before + 1 and is_pdf(path),
          "%d -> %d" % (before, annots(path)))


@row(15)
def _():
    path = copy_of("kept.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    heir = clone(view)
    BACKEND.geometry_fails = True
    close(view, "nein")
    sublime.drain()
    wait_for(lambda: not heir.valid or "pdfpane_err" in heir.status)
    BACKEND.geometry_fails = False
    kept = (heir.valid and heir.settings().get("pdf_pane")
            and V.for_view(heir) is None
            and len(heir.settings().get("pdf_pane_pending") or []) == 1)
    result = close(heir, "ja") if heir.valid else "gone"
    check("row 15: the heir's load fails: it stays open, keyed, with its "
          "mirror", bool(kept), "valid=%s keyed=%s" % (
              heir.valid, heir.settings().get("pdf_pane")))
    check("row 15: then ctrl+w, Ja: refused \"not open\"",
          result == "stayed" and "is not open in this tab" in line(heir),
          "%s %r" % (result, line(heir)))


@row(16)
def _():
    path = copy_of("wclose.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    clone(view)
    close_all(WIN, "close_window", "nein")
    sublime.drain()                     # the hand-over's tick
    dead = [vid for vid, each in V.VIEWERS.items()
            if not each.view.is_valid()]
    check("row 16: a window close with the original and its clone: no "
          "Viewer for a dead view", not dead, repr(dead))


# Row 17 (UNREAL option, Cancel after on_pre_close) is deleted with its
# premise: on_pre_close fires only for a close that goes ahead (15f, design
# 14.23.17.19 H; RC2, rcp, v39rig, R1, R31 (b)).


# ------------------------------------------------- S3: refusing in a close

@row(18)
def _():
    path = copy_of("read only.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    result = close(view, "ja")
    check("row 18: T7 read-only, ctrl+w, Ja: refused, the view stays, dirty",
          result == "stayed" and view.valid and view.is_dirty(), result)
    check("row 18: named back at the document after on_post_save, the mark "
          "pending", view.file_name() == path and unwritten(view) == 1,
          view.file_name())
    check("row 18: the read-only line, and no modal",
          "found it read-only" in line(view) and not sublime._errors,
          "%r %r" % (line(view), sublime._errors))
    writable(path)


@row(19)
def _():
    path = copy_of("held.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    held = OSError(13, "the file is held")
    held.winerror = 32
    BACKEND.write_fails = held
    real = savenet.why_unwritable if savenet else None
    if savenet:
        # D-1: Windows' CreateFile refusing with the winerror (the opener
        # it used to take never carries one on Windows).
        def create(*args):
            raise held
        savenet.why_unwritable = functools.partial(real, create=create)
    try:
        result = close(view, "ja")
    finally:
        if savenet:
            savenet.why_unwritable = real
    check("row 19: T7 held (winerror 32): refused, the \"held\" line",
          result == "stayed" and "open in another program" in line(view),
          "%s %r" % (result, line(view)))


@row(20)
def _():
    path = copy_of("exit.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    ran = close_all(WIN, "exit", "ja")
    check("row 20: T8, exit with hot exit off, Ja: refused, still running",
          not ran and view.valid and view.is_dirty() and unwritten(view) == 1,
          "exited=%s" % ran)
    writable(path)


def mixed(command):
    path = copy_of("mixed.pdf")
    notes = os.path.join(os.path.dirname(path), "notes.txt")
    view, viewer = open_tab(path)
    mark(viewer)
    first = text_tab(notes)
    read_only(path)
    WIN.active = first                  # notes.txt is asked first
    ran = close_all(WIN, command, "ja")
    with open(notes) as fh:
        written = fh.read() == "edited\n"
    writable(path)
    return ran, written, view


@row(21)
def _():
    ran, written, view = mixed("close_window")
    check("row 21: window close, notes.txt first, the PDF second: notes "
          "written, the PDF refused, the window stays",
          written and not ran and view.valid and unwritten(view) == 1,
          "written=%s closed=%s" % (written, ran))


@row(22)
def _():
    ran, written, view = mixed("exit")
    check("row 22: exit, notes.txt first, the PDF second: notes written, "
          "the PDF refused, Sublime stays",
          written and not ran and view.valid and unwritten(view) == 1,
          "written=%s exited=%s" % (written, ran))


def save_all_of(order, by_api=False, before=None):
    tabs = {}
    base = folder()
    path = os.path.join(base, "saved all.pdf")
    shutil.copy(FIXTURE, path)
    for name in order:
        if name == "pdf":
            tabs[name] = open_tab(path)
            mark(tabs[name][1])
        else:
            tabs[name] = (text_tab(os.path.join(base, name)), None)
    read_only(path)
    original = read(path)
    if before is not None:
        before()
    del LOG[:]
    (save_all_by_api if by_api else
     lambda win: close_all(win, "save_all"))(WIN)
    view = tabs["pdf"][0]
    hooked = sorted({entry[1] for entry in LOG if entry[0] == "pre"})
    texts = []
    for name in order:
        if name != "pdf":
            with open(os.path.join(base, name)) as fh:
                texts.append(fh.read() == "edited\n")
    result = dict(hooked=hooked, texts=all(texts), intact=read(path) == original,
                  pending=unwritten(view), line=line(view), boxes=len(BOXES))
    writable(path)
    return result


@row(23)
def _():
    # v3.11 (his decision): a save that cannot write the marks fails on
    # every route, Save All included, as at a read-only text file. Revert:
    # the refusal only while a close is in flight (v3.10): the PDF diverts,
    # no box, Save All goes on.
    for order in (["a.tex", "pdf", "b.tex"], ["pdf", "a.tex", "b.tex"]):
        reset()
        r = save_all_of(order)
        before_pdf = order[:order.index("pdf")]
        check("row 23: [model; rig rcp-saveall] Save All of %s, the PDF "
              "unwritable: refused with one box, Save All stops there (the "
              "buffers before it written)" % " ".join(order),
              r["boxes"] == 1 and r["hooked"] == sorted(
                  before_pdf + ["saved all.pdf"]),
              "%r boxes=%d" % (r["hooked"], r["boxes"]))
        check("row 23: %s: the PDF intact, the mark pending, the line"
              % " ".join(order),
              r["intact"] and r["pending"] == 1
              and "the last save attempt found it" in r["line"],
              repr(r["line"]))

@row(24)
def _():
    # v3.11: no scope to leave -- a key after a refusal changes nothing.
    # Revert: the close scope (File > Save then goes on, no box).
    path = copy_of("again.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    first = close(view, "ja")
    key(view)
    del BOXES[:]
    menu_save(view)
    check("row 24: a refusal, a key, then File > Save, still unwritable: "
          "refused again, one box, dirty",
          first == "stayed" and len(BOXES) == 1 and view.is_dirty(),
          "%s boxes=%d dirty=%s" % (first, len(BOXES), view.is_dirty()))
    check("row 24: the line",
          "the last save attempt found it" in line(view), repr(line(view)))
    writable(path)

@row(25)
def _():
    path = copy_of("fixed.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    read_only(path)
    close(view, "ja")
    had = bool(line(view))
    writable(path)
    key(view)
    ctrl_s(view)
    check("row 25: a refusal, then a ctrl+s that writes: written, the line "
          "gone", had and annots(path) == before + 1 and not line(view),
          "had=%s %r" % (had, line(view)))
    reset()
    path = copy_of("discarded.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    close(view, "ja")
    had = bool(line(view))
    viewer.drop_pending()
    check("row 25: a refusal, then Discard: the line gone",
          had and not line(view), repr(line(view)))
    writable(path)


# -------------------------------------------------------- S6: ctrl+s judges

@row(26)
def _():
    path = copy_of("locked.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    del view.commands[:]
    ctrl_s(view)
    check("row 26: ctrl+s, the PDF unwritable, a mark: no save started, the "
          "read-only line", "save" not in view.commands
          and "found it read-only" in line(view) and not sublime._errors,
          "%r %r" % (view.commands, line(view)))
    writable(path)


@row(27)
def _():
    path = copy_of("deleted.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    os.remove(path)
    ctrl_s(view)
    check("row 27: ctrl+s, the PDF deleted, a mark: \"deleted or moved\"",
          "found it deleted or moved" in line(view)
          and not os.path.exists(path),
          repr(line(view)))


@row(28)
def _():
    path = copy_of("heir.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    heir = clone(view)
    BACKEND.gate.clear()
    close(view, "nein")
    sublime.drain()
    del heir.commands[:]
    ctrl_s(heir)
    BACKEND.gate.set()
    check("row 28: ctrl+s on a heir before its load: the \"loading\" line, "
          "no save", "has not finished loading" in line(heir)
          and "save" not in heir.commands,
          "%r %r" % (heir.commands, line(heir)))
    wait_for(lambda: V.for_view(heir) is None
             or V.for_view(heir).layout is not None)


# ---------------------------------------------------------- S1: no room

@row(29)
def _():
    for marks in (0, 1):
        reset()
        path = copy_of("no room %d.pdf" % marks)
        original = read(path)
        view, viewer = open_tab(path)
        if marks:
            mark(viewer)
        real = tempfile.mkstemp

        def full(*args, **kwargs):
            raise OSError(28, "No space left on device")
        tempfile.mkstemp = full
        try:
            menu_save(view)
        finally:
            tempfile.mkstemp = real
        check("row 29: no room for the decoy, %d mark(s): refused \"noroom\", "
              "the PDF never written over" % marks,
              not wrote_over(path) and read(path) == original
              and "no room in the temp folder" in line(view),
              repr(line(view)))
        check("row 29: %d mark(s): the name back at the document" % marks,
              view.file_name() == path, view.file_name())


# ------------------------------------------------------------- the guards

@row(30)
def _():
    for marks in (0, 1):
        reset()
        path = copy_of("clone %d.pdf" % marks)
        original = read(path)
        view, viewer = open_tab(path)
        before = annots(path)
        if marks:
            mark(viewer)
        other = clone(view)
        menu_save(other)
        check("row 30: File > Save in a clone with the original open, %d "
              "mark(s): intact, written once" % marks,
              not wrote_over(path) and is_pdf(path)
              and annots(path) == before + marks
              and (marks or read(path) == original),
              "%d -> %d" % (before, annots(path)))


@row(31)
def _():
    path = copy_of("original.pdf")
    original = read(path)
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    target = os.path.join(os.path.dirname(path), "a copy.pdf")
    view.buf.name = target              # Sublime renames before on_pre_save
    menu_save(view)
    check("row 31: Save As to a new path with a mark: today's copy",
          read(path) == original and annots(target) == before + 1
          and view.file_name() == target,
          "%d -> %d" % (before, annots(target)))


@row(32)
def _():
    # v3.11: the tab's x reaches no command hook, and the refusal needs
    # none: Ja's save fails, so the tab stays [model; rig V311-1 asks
    # whether Sublime keeps a tab whose x-Ja save failed]. Revert: the
    # close scope (the save goes on, the tab closes, the mark is lost: B16).
    path = copy_of("closed by x.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    del BOXES[:]
    result = close(view, "ja", command=None)
    check("row 32: the x (no command hook), unwritable, a mark, Ja: refused, "
          "one box, the tab stays, dirty, the mark pending",
          result == "stayed" and len(BOXES) == 1 and view.is_dirty()
          and unwritten(view) == 1,
          "%s boxes=%d" % (result, len(BOXES)))
    check("row 32: no modal of PdfPane's, the line",
          not sublime._errors
          and "the last save attempt found it" in line(view),
          "%r %r" % (sublime._errors, line(view)))
    writable(path)

def completed_close():
    other = text_tab(os.path.join(folder(), "other.txt"))
    other.buf.modified = False          # clean: closes at once
    WIN.active = other
    close(other, "ja")


@row(37)
def _():
    path, heir, before, first, second = t6(before_load=True)
    had = "has not finished loading" in line(heir)
    BACKEND.gate.set()
    wait_for(lambda: V.for_view(heir) is not None
             and V.for_view(heir).layout is not None)
    check("row 37: the \"loading\" line is gone once the load completes",
          had and not line(heir), repr(line(heir)))
    reset()
    path = copy_of("repaired.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    del BOXES[:]
    menu_save(view)
    said = line(view)
    text = view.buf.text
    dirty_at_once = view.is_dirty()
    run_for(2500)                       # no completed save: nothing re-read
    # v3.11: the refused save completes nothing, so the tab never reads
    # clean and nothing is re-read (no B17 interval, no changed-on-disk
    # box: Q1). Revert: the close scope (clean until the re-read).
    check("row 37: File > Save, unwritable: refused (one box); dirty at "
          "once and after 2.5 s, the line unchanged, no re-read",
          len(BOXES) == 1
          and dirty_at_once and view.is_dirty() and line(view) == said
          and "the last save attempt found it" in said
          and view.buf.text == text,
          "dirty=%s/%s same text=%s %r" % (dirty_at_once, view.is_dirty(),
                                           view.buf.text == text, line(view)))
    writable(path)

def twin(view):
    """A second keyed view of the same buffer with a Viewer of its own: two
    views of one PDF that rebuild_views gave a Viewer each (a session that
    restored the keys onto a clone, RC10). UNREAL since R28 (a restored clone
    has no key) and NO-TWIN, and attach refuses it (design 2.6, C6): planted
    past that check, so these rows keep holding the save net's records per
    buffer against a second Viewer."""
    other = clone(view)
    other.settings().set("pdf_pane", True)
    other.settings().set("pdf_pane_path", view.settings().get("pdf_pane_path"))
    other.settings().set("pdf_pane_view", True)     # restored with the keys
    drawn_already = V._drawn_already
    V._drawn_already = lambda view: False
    try:
        viewer = V.attach(other)
    finally:
        V._drawn_already = drawn_already
    if viewer is None or not wait_for(lambda: viewer.layout is not None):
        raise RuntimeError("no Viewer, or it never laid out")
    return other, viewer


@row(39)
def _():
    path = copy_of("twins.pdf")
    a, wa = open_tab(path)
    b, wb = twin(a)
    before = annots(path)
    mark(wb)
    first = close(a, "nein")
    run_for(100)                        # the hand-over's tick
    mirror = len(b.settings().get("pdf_pane_pending") or [])
    wb._load_pending()                  # the read-back: a reload, a restart
    kept = len(wb.pending)
    ctrl_s(b)
    check("row 39: twins, a mark in B, A closed with Don't Save, then the "
          "read-back: B keeps its mark, the next write puts it in the PDF",
          first == "closed" and mirror == 1 and kept == 1
          and annots(path) == before + 1 and is_pdf(path),
          "%s mirror=%d read back=%d %d -> %d" % (
              first, mirror, kept, before, annots(path)))
    reset()
    path = copy_of("twins undo.pdf")
    a, wa = open_tab(path)
    b, wb = twin(a)
    mark(wb)
    L.on_pre_close(a)                   # UNREAL option: A stays after it
    run_for(100)
    check("row 39: UNREAL option, Cancel after on_pre_close on a twin: B "
          "stays keyed, with its mirror",
          b.settings().get("pdf_pane_path") == path
          and b.settings().get("pdf_pane")
          and len(b.settings().get("pdf_pane_pending") or []) == 1,
          "path=%r mirror=%d" % (b.settings().get("pdf_pane_path"),
                                 len(b.settings().get("pdf_pane_pending")
                                     or [])))


@row(40)
def _():
    path, heir, before, first, second = t6(before_load=True)
    had = "has not finished loading" in line(heir)
    BACKEND.geometry_fails = True
    BACKEND.gate.set()
    wait_for(lambda: "pdfpane_err" in heir.status)
    BACKEND.geometry_fails = False
    said = line(heir)
    check("row 40: refused \"loading\", then the heir's load fails: the "
          "\"loading\" line is replaced, \"Reload tries again\" remains",
          had and second == "stayed"
          and "could not open" in heir.status.get("pdfpane_err", "")
          and "has not finished loading" not in said
          and "is not open in this tab -- your 1 mark is kept" in said,
          "had=%s %s %r %r" % (had, second, said,
                               heir.status.get("pdfpane_err")))


@row(41)
def _():
    path = copy_of("counted.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    mark(viewer)
    read_only(path)
    first = close(view, "ja")
    two = line(view)
    viewer.undo_mark()
    one = line(view)
    writes = []
    real = view.set_status
    view.set_status = lambda key, value: (writes.append(key),
                                          real(key, value))
    for _ in range(20):
        viewer.update_status()
    view.set_status = real
    viewer.undo_mark()
    none = line(view)
    check("row 41: refused with 2 marks, one undone: the line says 1 mark",
          first == "stayed" and "your 2 marks" in two
          and "your 1 mark is not in" in one,
          "%s %r -> %r" % (first, two, one))
    check("row 41: and 20 polls after it write it 0 times",
          writes.count(V.SAVE_STATUS) == 0, repr(writes))
    check("row 41: the other undone too: no line, for no mark is unwritten",
          not none and unwritten(view) == 0, repr(none))
    writable(path)
    reset()
    path = copy_of("counted twins.pdf")
    a, wa = open_tab(path)
    b, wb = twin(a)
    mark(wb)
    read_only(path)
    ctrl_s(b)
    said = line(a)
    wa.update_status()                  # A has no marks of its own
    check("row 41: twins, B refused with 1 mark: A's poll leaves B's count",
          "your 1 mark is not in" in said and line(a) == said
          and line(b) == said, "%r -> %r" % (said, line(a)))
    writable(path)


# ---------------------------------------- v3.7.1: the kept tab (rows 42-84)
#
# A tab is KEPT when it is keyed, holds no Viewer, and PdfPane has tried to
# attach it: a heir whose load failed (T6 mid-compile, E1), a restored tab
# whose PDF is missing (E2) or whose load fails (E3), a project's tab (E5).
# Rows 44 (print_probe), 56 (test_wiring), 57 (test_savenet) and 77
# (boot_probe's start row, through Sublime's real loader) are elsewhere;
# 51, 58, 61-63 and 82 were dropped (v3.7.1).

ITEM = {"op": "add", "text": None, "page": 0, "kind": "Highlight",
        "rects": [[72.0, 72.0, 200.0, 90.0]], "contents": "",
        "colour": list(V.HIGHLIGHT_COLOUR)}
PASSWORD = "swordfish"


def mirror(view):
    return len(view.settings().get("pdf_pane_pending") or [])


def err(view):
    return view.get_status("pdfpane_err")


def loaded(view):
    viewer = V.for_view(view)
    return viewer is not None and viewer.layout is not None


def is_kept(view):
    return (view.valid and bool(view.settings().get("pdf_pane_path"))
            and V.for_view(view) is None)


def kept_heir(name, marks=1, more_clones=0):
    """T6's route into the kept state (E1): marks, a clone, Don't Save on
    the original, and the heir's load fails, as a mid-compile geometry()
    does. Its buffer is the original's, read-only as write_buffer left it."""
    path = copy_of(name)
    view, viewer = open_tab(path)
    for _ in range(marks):
        mark(viewer)
    heir = clone(view)
    others = [clone(view) for _ in range(more_clones)]
    BACKEND.geometry_fails = True
    close(view, "nein")
    wait_for(lambda: not heir.valid or err(heir))
    BACKEND.geometry_fails = False
    if not is_kept(heir):
        raise RuntimeError("no kept heir for %s" % name)
    return path, heir, others


def rebuilt():
    """rebuild_views as plugin_loaded reaches it: Sublime's decision read
    first (judge_all), then the rebuild (v3.10's order; the only caller in
    the package is plugin_loaded)."""
    V.judge_all()
    V.rebuild_views()


def restored(path, marks=1, clean=False):
    """A tab the session restored (hot exit, or a plugin reload): keyed, its
    mirror, no Viewer yet, and the saved page line. Read-only: whether a
    session restores the flag is unmeasured, and read-only is the harsher
    guess (the v3.6 attack's RO_RESTORED)."""
    buf = Buf(path, "\n", modified=not clean, scratch=clean)
    # Sublime's state for a restored buffer: the file's -- read from it
    # (clean), or carried by hot exit from a session whose buffer had it
    # (dirty; v3.12 keeps it so; premise P5, rig V312-5).
    buf.state = ("read", path)
    buf.read_only = True
    view = View(buf, WIN)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    if marks:
        view.settings().set("pdf_pane_pending",
                            [dict(ITEM) for _ in range(marks)])
    return view


def project_tab(path, marks=0, dirty=False):
    """A project opened mid-session hands back its PdfPane tab: keyed, its
    saved page lines, no Viewer -- and then an on_load (P13). Clean unless
    `dirty`: the workspace Sublime wrote kept the buffer (hot_exit_projects
    on, v39rig "Restored dirty or clean")."""
    # Clean, Sublime read the file itself: the PDF's bytes (v39rig, 116987
    # chars); dirty, hot exit kept PdfPane's page lines.
    if dirty:
        text = "\n" * 69
    else:
        with open(path, "rb") as pdf:
            text = pdf.read().decode("latin-1")
    buf = Buf(path, text, modified=dirty, scratch=not marks)
    # Sublime's state for a restored buffer: the file's -- read from it
    # (clean), or carried by hot exit from a session whose buffer had it
    # (dirty; v3.12 keeps it so; premise P5, rig V312-5).
    buf.state = ("read", path)
    buf.read_only = True
    view = View(buf, WIN)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    if marks:
        view.settings().set("pdf_pane_pending",
                            [dict(ITEM) for _ in range(marks)])
    return view


def encrypted(name, linearized=False):
    """verify.pdf with a user password, made by the real mutool."""
    import subprocess
    path = os.path.join(folder(), name)
    done = subprocess.run(["mutool", "clean"] + (["-l"] if linearized else [])
                          + ["-E", "aes-128", "-U", PASSWORD, FIXTURE, path],
                          capture_output=True)
    if done.returncode != 0 or not os.path.isfile(path):
        raise RuntimeError(done.stderr)
    return path


def activate(view):
    """He looks at the tab: on_activated, then the listener's own
    on_activated_async, then the UI thread."""
    WIN.active = view
    L.on_activated(view)
    L.on_activated_async(view)
    sublime.drain()


def rewritten(path, data=None):
    """A compile wrote the file again: its bytes (the same, or `data`), and
    a later mtime."""
    data = read(path) if data is None else data
    with open(path, "wb") as fh:
        fh.write(data)
    later = os.stat(path).st_mtime_ns + 3 * 10 ** 9
    os.utime(path, ns=(later, later))


def reload_tab(view):
    """PdfPane: Reload, as the palette runs it: only when it is enabled."""
    command = P.PdfPaneReloadCommand(view)
    if not command.is_enabled():
        return False
    command.run(None)
    sublime.drain()
    return True


def tried_once_more(view, before):
    """Wait for the attempt that started after `before` starts to end."""
    wait_for(lambda: STARTS.count(view.id()) > before
             and (not view.valid or V.for_view(view) is None
                  or loaded(view)), 20)


def refused_edits_since(start):
    return len(REFUSED_EDITS) - start


@row(42)
def _():
    path, heir, _ = kept_heir("reload me.pdf")
    before = annots(path)
    ctrl_s(heir)                        # S6: the "not open" line
    had = "is not open in this tab" in line(heir)
    enabled = reload_tab(heir)
    wait_for(lambda: loaded(heir))
    viewer = V.for_view(heir)
    check("row 42: Reload on a kept heir: enabled, a Viewer, pending 1, the "
          "line gone", had and enabled and loaded(heir)
          and len(viewer.pending) == 1 and not line(heir),
          "had=%s enabled=%s loaded=%s %r" % (had, enabled, loaded(heir),
                                              line(heir)))
    check("row 42: Reload says what it does",
          "PdfPane: opening reload me.pdf again" in STATUS, repr(STATUS[-3:]))
    run_for(1500)
    ctrl_s(heir)
    check("row 42: and ctrl+s writes the mark (+1)",
          annots(path) == before + 1 and is_pdf(path) and not unwritten(heir),
          "%d -> %d" % (before, annots(path)))


@row(43)
def _():
    for marks in (0, 1):
        reset()
        path, heir, _ = kept_heir("failed reload %d.pdf" % marks, marks)
        BACKEND.geometry_fails = True
        before = STARTS.count(heir.id())
        enabled = reload_tab(heir)
        tried_once_more(heir, before)
        BACKEND.geometry_fails = False
        check("row 43: a Reload that fails keeps the tab, %d mark(s)" % marks,
              enabled and STARTS.count(heir.id()) == before + 1
              and is_kept(heir) and mirror(heir) == marks
              and "Reload tries again" in err(heir),
              "enabled=%s valid=%s %r" % (enabled, heir.valid, err(heir)))


@row(45)
def _():
    path = copy_of("restored.pdf")
    view = restored(path, 1)
    BACKEND.geometry_fails = True
    rebuilt()
    tried_once_more(view, 0)
    BACKEND.geometry_fails = False
    kept = is_kept(view) and mirror(view) == 1
    result = close(view, "ja") if view.valid else "gone"
    check("row 45: a restored marked tab whose load fails: kept, its mirror",
          kept, "valid=%s mirror=%d" % (view.valid, mirror(view)))
    check("row 45: ctrl+w, Ja: refused \"not open\"",
          result == "stayed" and "is not open in this tab" in line(view),
          "%s %r" % (result, line(view)))


@row(46, BOTH)
def _(route, order):
    path, heir, _ = kept_heir("kept through a reload.pdf")
    BACKEND.geometry_fails = True
    before = STARTS.count(heir.id())
    reloaded(46, route, order)
    if route == "vouched":
        # A vouched reload carries _tried: the kept tab is not retried
        # (SUB+ C-9).
        sublime.drain()
        BACKEND.geometry_fails = False
        check("row 46: a kept heir through a vouched reload: not retried "
              "(C-9), still keyed, with its mirror",
              STARTS.count(heir.id()) == before and is_kept(heir)
              and mirror(heir) == 1, "valid=%s" % heir.valid)
        return
    tried_once_more(heir, before)
    BACKEND.geometry_fails = False
    check("row 46: a kept heir through a failing rebuild_views: it stays, "
          "keyed, with its mirror",
          STARTS.count(heir.id()) == before + 1 and is_kept(heir)
          and mirror(heir) == 1, "valid=%s" % heir.valid)


@row(47)
def _():
    path = encrypted("locked restored.pdf")
    view = restored(path, 1)
    tabs = len(WIN.views_)
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    first = list(PANELS.shown)
    check("row 47: a locked restored marked tab: ONE prompt, the same tab, "
          "its mirror", first == ["Password for locked restored.pdf:"]
          and is_kept(view) and mirror(view) == 1,
          "%r valid=%s" % (first, view.valid))
    PANELS.answer("not the password")
    wait_for(lambda: len(PANELS.shown) >= 2, 20)
    check("row 47: a wrong password asks again",
          PANELS.shown[1:] == ["Wrong password. Password for locked "
                               "restored.pdf:"], repr(PANELS.shown))
    PANELS.cancel()
    sublime.drain()
    check("row 47: Cancel: the tab stays, the answer's line stands (pwfocus "
          "E: \"needs a password -- PdfPane: Reload asks for it\")",
          is_kept(view) and mirror(view) == 1
          and err(view) == "PdfPane: locked restored.pdf needs a password -- "
          "PdfPane: Reload asks for it", repr(err(view)))
    asked = len(PANELS.shown)
    reload_tab(view)
    wait_for(lambda: len(PANELS.shown) > asked, 20)
    check("row 47: and Reload asks again", len(PANELS.shown) == asked + 1,
          repr(PANELS.shown))
    PANELS.answer(PASSWORD)
    wait_for(lambda: loaded(view), 20)
    viewer = V.for_view(view)
    check("row 47: the password opens THAT tab, its mark back, no new tab",
          loaded(view) and len(viewer.pending) == 1
          and len(WIN.views_) == tabs, "loaded=%s tabs %d -> %d" % (
              loaded(view), tabs, len(WIN.views_)))


@row(48)
def _():
    for answer in (PASSWORD, None):
        reset()
        path = encrypted("locked no marks.pdf")
        view = restored(path, 0, clean=True)
        tabs = len(WIN.views_)
        rebuilt()
        wait_for(lambda: PANELS.shown, 20)
        asked = len(PANELS.shown) == 1 and view.valid
        if answer:
            PANELS.answer(answer)
            wait_for(lambda: loaded(view), 20)
            check("row 48: S3 = B, a locked restored tab with no mark is "
                  "asked in place; OK: the same tab opens",
                  asked and loaded(view) and len(WIN.views_) == tabs,
                  "asked=%s loaded=%s" % (asked, loaded(view)))
        else:
            PANELS.cancel()
            sublime.drain()
            check("row 48: (pwfocus, his QF1) Cancel never closes: the tab "
                  "stays, locked, \"needs a password -- PdfPane: Reload asks "
                  "for it\"",
                  asked and is_kept(view) and view.id() in V._locked
                  and err(view) == "PdfPane: locked no marks.pdf needs a "
                  "password -- PdfPane: Reload asks for it"
                  and not any("needs a password" in m and "Reload" not in m
                              for m in STATUS),
                  "asked=%s valid=%s err=%r" % (asked, view.valid,
                                                err(view)))
    reset()
    path = copy_of("not locked no marks.pdf")
    view = restored(path, 0, clean=True)
    BACKEND.geometry_fails = True
    rebuilt()
    tried_once_more(view, 0)
    BACKEND.geometry_fails = False
    check("row 48: an unlocked tab with no mark whose load fails: closed, "
          "nothing asked", not view.valid and not PANELS.shown,
          "valid=%s %r" % (view.valid, PANELS.shown))


@row(49)
def _():
    path = copy_of("polled.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    first = close(view, "ja")
    writable(path)
    real, fired = V.unwritten, []

    def racing(each):
        # The F4-race plant: a poll that counts the marks, and the UI
        # thread's flush landing between that count and its write.
        n = real(each)
        if not fired:
            fired.append(1)
            viewer.flush_pending()
        return n
    writes = []
    real_set = view.set_status
    view.set_status = lambda key, value: (writes.append(key),
                                          real_set(key, value))
    V.unwritten = racing
    try:
        viewer.update_status()
    finally:
        V.unwritten = real
    for _ in range(20):
        viewer.update_status()
    view.set_status = real_set
    n, said = unwritten(view), line(view)
    true = (not said) if n == 0 else ("your %d mark is not in" % n in said)
    check("row 49: a refusal, then 21 polls (the first with the F4-race "
          "plant): the save line written 0 times",
          first == "stayed" and writes.count(V.SAVE_STATUS) == 0,
          "%s %r" % (first, writes))
    check("row 49: and the line is true: its count is the marks'", true,
          "n=%d %r" % (n, said))


@row(50)
def _():
    path = copy_of("undone.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    mark(viewer)
    read_only(path)
    first = close(view, "ja")
    two = line(view)
    viewer.update_status = lambda: None     # no poll, not even undo's own
    viewer.undo_mark()
    one = line(view)
    viewer.undo_mark()
    none = line(view)
    del viewer.update_status
    check("row 50: the count follows an undo with no poll: 2, 1, and at 0 no "
          "line", first == "stayed" and "your 2 marks are not in" in two
          and "your 1 mark is not in" in one and not none,
          "%r -> %r -> %r" % (two, one, none))
    writable(path)


def no_room(fn):
    real = tempfile.mkstemp

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")
    tempfile.mkstemp = full
    try:
        return fn()
    finally:
        tempfile.mkstemp = real


@row(52)
def _():
    path = copy_of("room again.pdf")
    view, viewer = open_tab(path)
    no_room(lambda: menu_save(view))
    had = "found no room in the temp folder" in line(view)
    run_for(1500)
    menu_save(view)
    check("row 52: \"noroom\", then a save with room: no line",
          had and not line(view), "had=%s %r" % (had, line(view)))


@row(53, BOTH)
def _(route, order):
    path = copy_of("restarted.pdf")
    view = restored(path, 1)
    # A restart: the session kept the view settings, not the status (RC-K3).
    view.settings().set("pdf_pane_save_reason", ["read-only", ""])
    rebuilt()
    gone = V.save_reason(view)[0] is None
    wait_for(lambda: loaded(view))
    check("row 53: C13 = B, at a restart (the reason kept, no status) the "
          "reason goes, and no line comes back with the load",
          gone and loaded(view) and not line(view), repr(line(view)))
    reset()
    path = copy_of("plugin reloaded.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    close(view, "ja")
    shown = line(view)
    reloaded(53, route, order)
    stays = bool(shown) and line(view) == shown \
        and V.save_reason(view)[0] == "read-only"
    wait_for(lambda: loaded(view))
    check("row 53: at a plugin reload a shown line stays",
          stays, "%r -> %r" % (shown, line(view)))
    writable(path)


@row(54)
def _():
    start = len(REFUSED_EDITS)
    path, heir, _ = kept_heir("kept saved.pdf")
    original = read(path)
    menu_save(heir)
    dirty = heir.is_dirty()             # right after its on_post_save
    run_for(3000)                       # a re-read would come in this time
    check("row 54: [model; rig K7(a)] a kept heir, File > Save: the PDF "
          "intact, mirror 1, the \"not open\" line, dirty after on_post_save",
          read(path) == original and mirror(heir) == 1
          and "is not open in this tab" in line(heir) and dirty
          and heir.is_dirty(),
          "dirty=%s/%s mirror=%d %r" % (dirty, heir.is_dirty(), mirror(heir),
                                        line(heir)))
    for order in (["a.tex", "pdf", "b.tex"], ["pdf", "a.tex", "b.tex"]):
        reset()
        base = folder()
        for name in order:
            if name == "pdf":
                path, heir, _ = kept_heir("kept saved all.pdf")
            else:
                text_tab(os.path.join(base, name))
        original = read(path)
        del LOG[:]
        del BOXES[:]
        ran = close_all(WIN, "save_all")
        dirty = heir.is_dirty()
        texts = []
        for name in order:
            if name != "pdf":
                with open(os.path.join(base, name)) as fh:
                    texts.append(fh.read() == "edited\n")
        hooked = sorted({entry[1] for entry in LOG if entry[0] == "pre"})
        before_pdf = order[:order.index("pdf")]
        # v3.11: a kept heir cannot write its marks, so Save All stops at it
        # with Sublime's box, as at a read-only text file (rcp-saveall).
        # Revert: the close scope (Save All goes on, no box).
        check("row 54: Save All of %s with a kept heir: refused \"not "
              "open\", one box, Save All stops there; the PDF intact, "
              "mirror 1, the line, dirty" % " ".join(order),
              len(BOXES) == 1 and read(path) == original
              and hooked == sorted(before_pdf + ["kept saved all.pdf"])
              and mirror(heir) == 1 and dirty
              and "is not open in this tab" in line(heir),
              "%r boxes=%d dirty=%s %r" % (hooked, len(BOXES), dirty,
                                           line(heir)))
    check("row 54: and no edit refused on the read-only buffer",
          refused_edits_since(start) == 0, repr(REFUSED_EDITS[start:]))


@row(55)
def _():
    path, heir, _ = kept_heir("kept then reloaded.pdf")
    menu_save(heir)
    had = "is not open in this tab" in line(heir)
    reload_tab(heir)
    wait_for(lambda: loaded(heir))
    check("row 55: after row 54's save, Reload succeeds: the line is gone",
          had and loaded(heir) and not line(heir), repr(line(heir)))


@row(59)
def _():
    path, heir, _ = kept_heir("reverted.pdf")
    heir.buf.text = read(path).decode("latin-1")   # a clean re-read
    heir.buf.modified = False
    L.on_load(heir)
    check("row 59: [model, contrary to RC-K7(c)] K0 at on_load on a clean "
          "kept heir: the empty line, dirty",
          heir.is_dirty() and heir.buf.text == V.KEPT_TEXT,
          "dirty=%s %d chars" % (heir.is_dirty(), len(heir.buf.text)))
    sublime.drain()


@row(60, BOTH)
def _(route, order):
    path, heir, _ = kept_heir("reload clean.pdf")
    heir.buf.modified = False           # clean, over its mark
    away = path + " away"
    os.rename(path, away)               # attach returns before any load
    reloaded(60, route, order)
    dirty = heir.is_dirty()
    os.rename(away, path)
    check("row 60: [model] K0 in rebuild_views: a clean marked kept tab, a "
          "plugin reload with its PDF away: dirty", dirty and is_kept(heir),
          "dirty=%s" % dirty)
    reset()
    path, heir, _ = kept_heir("kept clean.pdf")
    heir.buf.modified = False
    BACKEND.geometry_fails = True
    before = STARTS.count(heir.id())
    reload_tab(heir)
    tried_once_more(heir, before)
    BACKEND.geometry_fails = False
    check("row 60: [model] K0 in _kept: a clean marked kept tab whose "
          "Reload fails: dirty", heir.is_dirty() and is_kept(heir),
          "dirty=%s" % heir.is_dirty())


@row(64)
def _():
    for variant in ("fails", "loads"):
        reset()
        path, u1, (u2,) = kept_heir("two clones %s.pdf" % variant,
                                     more_clones=1)
        ctrl_s(u1)                      # S6: the "not open" line
        f2 = ("is not open in this tab -- your 1 mark is kept in it"
              in line(u1)
              and "is not open in its other tab -- your 1 mark is kept "
              "there; PdfPane: Reload in that tab tries again" in line(u2))
        BACKEND.gate.clear()            # u2 is loading at its refresh
        close(u1, "nein")               # u2 is the heir now
        sublime.drain()                 # finish_hand_over has run, in the close
        loading = V.for_view(u2) is not None and not loaded(u2)
        at_hand_over = line(u2)
        BACKEND.geometry_fails = variant == "fails"
        BACKEND.gate.set()
        wait_for(lambda: V.for_view(u2) is None or loaded(u2))
        BACKEND.geometry_fails = False
        after = line(u2)
        if variant == "fails":
            check("row 64: F2, a kept heir and a clone: \"this tab\" on the "
                  "heir, \"its other tab ... Reload in that tab\" on the "
                  "clone", f2, "%r / %r" % (line(u1), line(u2)))
        check("row 64: %s: the next heir, still loading at the hand-over, "
              "reads \"this tab\" from finish_hand_over on" % variant,
              loading and "is not open in this tab" in at_hand_over,
              "loading=%s %r" % (loading, at_hand_over))
        if variant == "fails":
            check("row 64: its load fails asynchronously: _kept leaves "
                  "\"this tab\"", is_kept(u2)
                  and "is not open in this tab -- your 1 mark is kept in it"
                  in after, repr(after))
        else:
            check("row 64: its load lands: the \"not open\" line is gone",
                  loaded(u2) and not after, repr(after))


@row(65)
def _():
    path = copy_of("e2 saved.pdf")
    view = restored(path, 1)
    away = path + " away"
    os.rename(path, away)
    rebuilt()                   # E2: not there right now
    menu_save(view)                     # K4: missing, no Viewer
    before = line(view)
    os.rename(away, path)
    reload_tab(view)
    wait_for(lambda: loaded(view))
    after = line(view)
    check("row 65: E2, File > Save: the remedy goes through Reload",
          before.endswith("found it deleted or moved; PdfPane: Reload when "
                          "it is back, then save again"), repr(before))
    check("row 65: then Reload: the remedy is rewritten for a Viewer",
          loaded(view) and after.endswith(
              "found it deleted or moved; save again when it is back"),
          repr(after))


@row(66)
def _():
    path = encrypted("linearized.pdf", linearized=True)
    tail = P.looks_encrypted(path)
    view = restored(path, 1)
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    asked = len(PANELS.shown)
    PANELS.answer(PASSWORD)
    wait_for(lambda: loaded(view), 20)
    viewer = V.for_view(view)
    check("row 66: F5, a linearized encrypted kept tab (the tail test says "
          "no): one prompt, and it loads, its mark back",
          not tail and asked == 1 and loaded(view)
          and len(viewer.pending) == 1,
          "tail=%s asked=%d loaded=%s" % (tail, asked, loaded(view)))


@row(67)
def _():
    path = copy_of("past tense.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    mark(viewer)
    read_only(path)
    first = close(view, "ja")
    writable(path)                      # the cause is gone; nothing re-asks
    mark(viewer)                        # a third mark
    check("row 67: F6, a read-only refusal, chmod, a third mark: the line "
          "is in the past tense, and true", first == "stayed" and line(view)
          == "PdfPane: your 3 marks are not in past tense.pdf yet -- the "
          "last save attempt found it read-only; clear that, then save "
          "again", repr(line(view)))


def refused_then_kept(name, cause):
    """A refusal for `cause` while the tab is loaded, then Don't Save, and
    the clone the tab goes to is kept (its load fails)."""
    path = copy_of(name)
    view, viewer = open_tab(path)
    mark(viewer)
    heir = clone(view)
    real = savenet.why_unwritable
    if cause == "read-only":
        read_only(path)
    else:
        error = OSError(13, "refused")
        error.winerror = {"held": 32, "denied": 5}[cause]
        BACKEND.write_fails = error

        def create(*args):              # D-1: CreateFile's refusal
            raise error
        savenet.why_unwritable = functools.partial(real, create=create)
    try:
        result = close(view, "ja")
    finally:
        savenet.why_unwritable = real
        BACKEND.write_fails = None
    loaded_line = line(view)
    BACKEND.geometry_fails = True
    close(view, "nein")
    wait_for(lambda: not heir.valid or err(heir))
    BACKEND.geometry_fails = False
    writable(path)
    return result, loaded_line, heir


@row(68, BOTH)
def _(route, order):
    steps = {"read-only": ("clear that, then save again",
                           "clear that, then PdfPane: Reload and save again"),
             "held": ("close it there, then save again",
                      "close it there, then PdfPane: Reload and save again"),
             "denied": ("save again when it can be written",
                        "PdfPane: Reload, then save again when it can be "
                        "written")}
    for cause, (with_viewer, without) in sorted(steps.items()):
        reset()
        result, before, heir = refused_then_kept("then kept %s.pdf" % cause,
                                                 cause)
        check("row 68: E-8, refused %s, then the tab kept: \"%s\""
              % (cause, without), result == "stayed"
              and before.endswith("; " + with_viewer) and is_kept(heir)
              and line(heir).endswith("; " + without),
              "%r -> %r" % (before, line(heir)))
    reset()
    path, heir, _ = kept_heir("kept then deleted.pdf")
    os.remove(path)
    menu_save(heir)
    check("row 68: missing with no Viewer: \"PdfPane: Reload when it is "
          "back, then save again\"", line(heir).endswith(
              "found it deleted or moved; PdfPane: Reload when it is back, "
              "then save again"), repr(line(heir)))
    reset()
    path = copy_of("read only then reloaded.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    close(view, "ja")
    before = line(view)
    BACKEND.geometry_fails = True
    reloaded(68, route, order)
    # A plugin reload reads no file now: the tab's boxes cross (SUB+ C-5'),
    # so it keeps a Viewer and its line keeps the remedy for one.
    carried = loaded(view) and line(view) == before
    check("row 68: a plugin reload builds from the carry: the Viewer and "
          "its line kept", carried, "%r -> %r" % (before, line(view)))
    restart()                           # no carry: its load fails
    tried_once_more(view, STARTS.count(view.id()) - 1)
    BACKEND.geometry_fails = False
    check("row 68: minor 5 by a restart whose load fails: _kept "
          "rewrites the remedy for no Viewer",
          before.endswith("; clear that, then save again") and is_kept(view)
          and line(view).endswith(
              "; clear that, then PdfPane: Reload and save again"),
          "%r -> %r" % (before, line(view)))
    writable(path)


@row(69, BOTH)
def _(route, order):
    path, heir, _ = kept_heir("no marks kept.pdf", marks=0)
    BACKEND.geometry_fails = True
    before = STARTS.count(heir.id())
    reload_tab(heir)
    tried_once_more(heir, before)
    kept = is_kept(heir)
    before = STARTS.count(heir.id())
    reloaded(69, route, order)
    if route == "vouched":
        # Not retried (SUB+ C-9): it stays kept.
        sublime.drain()
        BACKEND.geometry_fails = False
        check("row 69: a kept heir with no mark: a failed Reload keeps it, "
              "and a vouched reload does not retry it (C-9)",
              kept and is_kept(heir) and STARTS.count(heir.id()) == before,
              "kept=%s valid=%s" % (kept, heir.valid))
        return
    tried_once_more(heir, before)
    BACKEND.geometry_fails = False
    check("row 69: S8 (C11), a kept heir with no mark: a failed Reload keeps "
          "it, a failed rebuild_views closes it", kept and not heir.valid,
          "kept=%s valid=%s" % (kept, heir.valid))


@row(70)
def _():
    # v3.11: both saves refused "not open": dirty throughout, the text as
    # it was. Revert: the close scope (the first save goes on: K0 writes
    # KEPT_TEXT).
    path, heir, _ = kept_heir("saved twice.pdf")
    text = heir.buf.text
    menu_save(heir)
    first = heir.is_dirty() and heir.buf.text == text
    run_for(1500)
    menu_save(heir)
    check("row 70: [model, IDENT=1] two File > Saves on a kept heir: both "
          "refused, dirty throughout, the text unchanged",
          first and heir.is_dirty() and heir.buf.text == text,
          "first=%s second=%s" % (first, heir.is_dirty()))

@row(72)
def _():
    path = copy_of("project.pdf")
    view = project_tab(path)
    L.on_load(view)
    wait_for(lambda: loaded(view))
    check("row 72: K6 rule 2a, a project tab's on_load gives it a Viewer",
          loaded(view) and view.id() in V._tried, "loaded=%s" % loaded(view))


@row(73)
def _():
    path = copy_of("project pending.pdf")
    view = project_tab(path)
    saved = V._discovery_started
    V._backend, V._backend_error, V._discovery_started = None, None, True
    try:
        L.on_load(view)
        sublime.drain()
        before = V.for_view(view) is None and not STARTS
        V._discovered(BACKEND, None)    # discovery answers
        sublime.drain()
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started = saved
    wait_for(lambda: loaded(view))
    check("row 73: K6 with discovery pending: nothing yet, then ONE Viewer "
          "once it answers", before and STARTS == [view.id()]
          and loaded(view), "before=%s starts=%r" % (before, STARTS))


@row(74)
def _():
    # v3.10: a clean marked arrival is Sublime's own decision (Ja or Nein
    # at the box, hot_exit_projects off): the list goes, no dot. A dirty
    # one is hot exit's keep: the list stays. Revert: judge_restored made a
    # no-op flips the clean arm (dirty, mirror 1). The dirty arm holds page
    # lines, as v39rig measured, so it stands on either of the judge's two
    # signs alone (is_dirty() is pinned by t310more's T21).
    path = copy_of("project marked.pdf")
    clean = project_tab(path, marks=1)
    BACKEND.geometry_fails = True
    L.on_load(clean)
    clean_at_once = clean.is_dirty()
    tried_once_more(clean, 0)
    dropped = (not clean.settings().get("pdf_pane_pending")
               and not (clean.valid and clean.is_dirty()))
    path2 = copy_of("project marked dirty.pdf")
    hot = project_tab(path2, marks=1, dirty=True)
    L.on_load(hot)
    hot_at_once = hot.is_dirty()
    tried_once_more(hot, 0)
    BACKEND.geometry_fails = False
    check("row 74: K6 v3.10, a marked project tab whose load fails: clean "
          "arrival dropped (no mark, no dot); dirty arrival kept, dirty, "
          "mirror 1",
          not clean_at_once and dropped
          and hot_at_once and is_kept(hot) and hot.is_dirty()
          and mirror(hot) == 1,
          "clean: at once=%s dropped=%s valid=%s | dirty: at once=%s "
          "kept=%s dirty=%s mirror=%s" % (
              clean_at_once, dropped, clean.valid, hot_at_once,
              is_kept(hot), hot.is_dirty(), mirror(hot)))


@row(75)
def _():
    path, heir, _ = kept_heir("kept twice.pdf", marks=0)
    BACKEND.geometry_fails = True
    before = STARTS.count(heir.id())
    reload_tab(heir)
    tried_once_more(heir, before)
    before = STARTS.count(heir.id())
    heir.buf.text = read(path).decode("latin-1")   # a re-read: on_load
    heir.buf.modified = False
    L.on_load(heir)
    sublime.drain()
    tried_once_more(heir, before)
    BACKEND.geometry_fails = False
    check("row 75: K6 rule 2b, a no-mark tab kept by a failed Reload, then "
          "on_load: it stays, not retried",
          is_kept(heir) and STARTS.count(heir.id()) == before,
          "valid=%s attempts=%d" % (heir.valid,
                                    STARTS.count(heir.id()) - before))


@row(76)
def _():
    path = encrypted("opened locked.pdf")
    V._open_pdf(WIN, path, False, None)
    view = WIN.find_open_file(path)
    wait_for(lambda: PANELS.shown, 20)
    before = STARTS.count(view.id())
    L.on_load(view)
    sublime.drain()
    if STARTS.count(view.id()) > before:
        wait_for(lambda: len(PANELS.shown) > 1, 20)
    check("row 76: W15, an _open_pdf tab asked in place, then on_load: one "
          "prompt", len(PANELS.shown) == 1 and view.valid
          and STARTS.count(view.id()) == before, repr(PANELS.shown))
    PANELS.cancel()
    sublime.drain()


@row(78)
def _():
    for marks in (0, 1):
        reset()
        path = copy_of("e2 back %d.pdf" % marks)
        data = read(path)
        view = restored(path, marks, clean=not marks)
        os.remove(path)
        rebuilt()
        tried = view.id() in V._tried
        cut = data[:len(data) // 10]    # back, mid-compile
        with open(path, "wb") as fh:
            fh.write(cut)
        view.buf.text, view.buf.modified = cut.decode("latin-1"), False
        before = STARTS.count(view.id())
        L.on_load(view)
        sublime.drain()
        tried_once_more(view, before)
        check("row 78: E-2, E2 with %d mark(s): in _tried after "
              "rebuild_views; the PDF back and an on_load: it stays (2b)"
              % marks, tried and is_kept(view)
              and STARTS.count(view.id()) == before
              and mirror(view) == marks,
              "tried=%s valid=%s" % (tried, view.valid))


@row(80)
def _():
    # (a), (b): Q-control-midcompile.
    path, heir, _ = kept_heir("compiled.pdf")
    data = read(path)
    before = annots(path)
    rewritten(path, data[:len(data) // 2])        # mid-compile
    partial = not V.complete_on_disk(path)
    attempts = STARTS.count(heir.id())
    activate(heir)
    tried_once_more(heir, attempts)
    mid = partial and STARTS.count(heir.id()) == attempts and is_kept(heir)
    rewritten(path, data)                         # the compile finished
    activate(heir)
    wait_for(lambda: loaded(heir))
    run_for(1500)
    if loaded(heir):
        ctrl_s(heir)
    check("row 80: [model; rig K9] K7, a kept heir, its compile finished: "
          "the activation reopens it, the mark is written",
          loaded(heir) and annots(path) == before + 1,
          "loaded=%s %d -> %d" % (loaded(heir), before, annots(path)))
    check("row 80: mid-compile: nothing", mid,
          "partial=%s attempts=%d" % (partial, STARTS.count(heir.id())
                                      - attempts))
    # (c): Q-e2-file-back.
    reset()
    path = copy_of("e2 file back.pdf")
    view = restored(path, 1)
    away = path + " away"
    os.rename(path, away)
    rebuilt()
    os.rename(away, path)
    activate(view)
    wait_for(lambda: loaded(view))
    check("row 80: E2's file back: the activation loads it",
          loaded(view) and len(V.for_view(view).pending) == 1,
          "loaded=%s" % loaded(view))
    # (d): Q-project-activated-first.
    reset()
    path = copy_of("project activated.pdf")
    view = project_tab(path)
    BACKEND.geometry_fails = True
    activate(view)
    sublime.drain()
    untouched = not STARTS and is_kept(view)
    L.on_load(view)                     # rule 2a, as before Q-ACT
    tried_once_more(view, 0)
    BACKEND.geometry_fails = False
    check("row 80: a project tab activated before its on_load: untouched",
          untouched, "attempts=%d" % len(STARTS))
    # (e): Q-heir-activated-before-tick.
    reset()
    path = encrypted("heir locked.pdf")
    V._open_pdf(WIN, path, False, None, PASSWORD)
    view = WIN.find_open_file(path)
    wait_for(lambda: loaded(view), 20)
    run_for(1500)
    mark(V.for_view(view))
    heir = clone(view)
    L.on_pre_close(view)                # Don't Save: the keys and the
    view.valid = False                  # Viewer now (15f)
    activate(heir)                      # Sublime focuses the clone
    wait_for(lambda: loaded(heir), 20)
    run_for(500)
    check("row 80: a heir activated right after the hand-over: no prompt, "
          "it loads with the password, pending 1",
          not PANELS.shown and loaded(heir)
          and len(V.for_view(heir).pending) == 1,
          "%r loaded=%s" % (PANELS.shown, loaded(heir)))
    # (f): Q-persistent-failure.
    reset()
    path, heir, _ = kept_heir("persistent.pdf")
    BACKEND.geometry_fails = True
    attempts = STARTS.count(heir.id())
    for _ in range(10):
        activate(heir)
        tried_once_more(heir, STARTS.count(heir.id()) - 1)
    BACKEND.geometry_fails = False
    check("row 80: a persistent failure on an unchanged file: 10 "
          "activations, 0 reopens",
          STARTS.count(heir.id()) == attempts and is_kept(heir),
          "reopens=%d" % (STARTS.count(heir.id()) - attempts))
    # (g): Q-cancel-returns-focus, as specified and with the file written
    # again in every round (which the file test alone lets through).
    for rewrite in (False, True):
        reset()
        path = encrypted("cancelled %s.pdf" % rewrite, linearized=True)
        view = restored(path, 1)
        rebuilt()
        wait_for(lambda: PANELS.shown, 20)
        for _ in range(5):
            PANELS.cancel()
            sublime.drain()
            if rewrite:
                rewritten(path)
            asked = len(PANELS.shown)
            attempts = STARTS.count(view.id())
            activate(view)              # the focus is back on the tab
            if STARTS.count(view.id()) > attempts:
                wait_for(lambda: len(PANELS.shown) > asked, 20)
        check("row 80: a linearized locked tab, Cancel and the focus back, 5 "
              "rounds%s: 1 prompt, 1 geometry run" % (
                  ", the file written again each time" if rewrite else ""),
              len(PANELS.shown) == 1 and STARTS.count(view.id()) == 1
              and is_kept(view) and mirror(view) == 1,
              "prompts=%d runs=%d" % (len(PANELS.shown),
                                      STARTS.count(view.id())))
    # (h): Q-click-during-prompt, the same two ways.
    for rewrite in (False, True):
        reset()
        path = encrypted("clicked %s.pdf" % rewrite, linearized=True)
        view = restored(path, 0, clean=True)
        rebuilt()
        wait_for(lambda: PANELS.shown, 20)
        if rewrite:
            rewritten(path)
        attempts = STARTS.count(view.id())
        activate(view)                  # a click on the tab while it is asked
        if STARTS.count(view.id()) > attempts:
            wait_for(lambda: len(PANELS.shown) > 1 or not view.valid, 20)
        stays = view.valid
        PANELS.answer(PASSWORD)
        wait_for(lambda: loaded(view), 20)
        check("row 80: a click on a no-mark locked tab while it is asked%s: "
              "it stays, and the answer opens it" % (
                  ", its file written again" if rewrite else ""),
              stays and loaded(view) and len(PANELS.shown) == 1,
              "stays=%s loaded=%s %r" % (stays, loaded(view), PANELS.shown))


@row(81)
def _():
    path, heir, _ = kept_heir("box reload.pdf")
    data = read(path)
    rewritten(path)                     # what Sublime's box is about
    activate(heir)                      # the box hands back: before the bytes
    wait_for(lambda: loaded(heir))
    reopened = loaded(heir)
    heir.buf.text = data.decode("latin-1")    # its Reload: the bytes, no event
    viewer = V.for_view(heir)
    if viewer is not None:
        viewer.poll()
        sublime.drain()
    check("row 81: [model; rig K9(d)] Sublime's box Reload on a kept tab: K7 "
          "reopens it at the activation, and the poll's repair takes the "
          "bytes back", reopened and viewer.buffer_is_ours()
          and heir.is_dirty() and len(viewer.pending) == 1,
          "reopened=%s" % reopened)


@row(83)
def _():
    # UNREAL option: file_name() answers what Sublime made of a retarget
    # (the temp folder through a link, as an 8.3 TEMP expanded or a
    # junctioned package would be). The finish puts the document's own
    # name back, for the decoy and for REFUSAL.
    link = os.path.join(ROOT, "TEMP LINK")
    if not os.path.islink(link):
        os.symlink(TEMP, link)
    results = {}
    for kind in ("decoy", "refusal"):
        reset()
        path = copy_of("resolved %s.pdf" % kind)
        view, viewer = open_tab(path)
        RESOLVED[0] = True
        tempfile.tempdir = link
        during_save = []
        during(lambda: during_save.append(view.file_name()))
        try:
            if kind == "decoy":
                menu_save(view)
            else:
                WINDOWS[0] = False      # the T-child: IX does not hold here
                no_room(lambda: menu_save(view))
        finally:
            tempfile.tempdir = TEMP
            RESOLVED[0] = False
        name = during_save[0] if during_save else None
        results[kind] = (name is not None and name != path
                         and name == os.path.realpath(name),
                         view.file_name() == path)
    check("row 83: UNREAL option, the name resolved by Sublime: the finish "
          "puts the document's name back, for the decoy and for REFUSAL",
          all(a and b for a, b in results.values())
          and os.path.realpath(link) != link
          and os.path.realpath(REFUSAL_FOLDER) != REFUSAL_FOLDER,
          repr(results))


def _():
    link = os.path.join(ROOT, "TEMP LINK")
    if not os.path.islink(link):
        os.symlink(TEMP, link)
    results = {}
    for kind in ("decoy", "refusal"):
        reset()
        path = copy_of("timer %s.pdf" % kind)
        view, viewer = open_tab(path)
        RESOLVED[0] = True
        tempfile.tempdir = link
        try:
            if kind == "decoy":
                menu_save(view, withhold_post=True)
            else:
                WINDOWS[0] = False      # the T-child: IX does not hold here
                no_room(lambda: menu_save(view, withhold_post=True))
            during = view.file_name()
            run_for(6000)
        finally:
            tempfile.tempdir = TEMP
            RESOLVED[0] = False
        # Sublime's form of the name, which is not the string we gave.
        results[kind] = (during != path
                         and during == os.path.realpath(during),
                         view.file_name() == path)
    check("row 83: UNREAL option, on_post_save withheld and the name "
          "resolved by Sublime: the timer puts it back, for the decoy and "
          "for REFUSAL", all(a and b for a, b in results.values())
          and os.path.realpath(link) != link
          and os.path.realpath(REFUSAL_FOLDER) != REFUSAL_FOLDER,
          repr(results))
    reset()
    path = copy_of("timer moved.pdf")
    view, viewer = open_tab(path)
    menu_save(view, withhold_post=True)
    decoy = view.file_name()
    elsewhere = os.path.join(os.path.dirname(path), "detached.txt")
    view.buf.name = elsewhere           # some other code moved the tab
    run_for(6000)
    check("row 83: a tab moved elsewhere before the 5 s: the timer leaves it",
          view.file_name() == elsewhere, repr(view.file_name()))
    view.buf.name = path
    if os.path.exists(decoy):
        os.remove(decoy)                # nothing put it back, so nothing
                                        # removed it either


@row(84)
def _():
    path = copy_of("rerun.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    before = view.buf.text
    V.VIEWERS.clear()                   # a module re-run retired the Viewer,
    BACKEND.gate.clear()                # its picture still on the page lines
    rebuilt()                   # K0, then attach (its load held)
    kept_lines = view.buf.text == before and view.is_dirty()
    BACKEND.gate.set()
    wait_for(lambda: loaded(view))
    viewer.close()
    check("row 84: [model] K0 on a dirty marked tab with no registered "
          "Viewer: the page lines untouched", kept_lines,
          "%d -> %d chars" % (len(before), len(view.buf.text)))



# ------------------------------------- v3.10 / v3.11: Sublime's own decision

import sublime_plugin as SP             # noqa: E402  (the seen set lives here)


def new_host():
    """A Sublime start: a new plugin host has met no view."""
    SP.__dict__.pop("_pdfpane_views_seen", None)


def sublime_restored(path, marks=1, dirty=False, text=None):
    """A tab as Sublime hands it back (v39rig "Restored dirty or clean"):
    dirty with PdfPane's page lines (hot exit kept the buffer), or clean
    with the PDF's bytes (Sublime read the file); keyed, the mirror."""
    if text is None:
        text = "\n" * 3 if dirty else read(path).decode("latin-1")
    buf = Buf(path, text, modified=dirty, scratch=not dirty)
    # Sublime's state for a restored buffer: the file's -- read from it
    # (clean), or carried by hot exit from a session whose buffer had it
    # (dirty; v3.12 keeps it so; premise P5, rig V312-5).
    buf.state = ("read", path)
    buf.read_only = True
    view = View(buf, WIN)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    if marks:
        view.settings().set("pdf_pane_pending",
                            [dict(ITEM) for _ in range(marks)])
    return view


def written_once(name):
    """A PDF whose one mark a save has already written: before + 1."""
    path = copy_of(name)
    view, viewer = open_tab(path)
    mark(viewer)
    ctrl_s(view)
    run_for(1500)
    count = annots(path)
    reset()
    return path, count


def dropped(view):
    return (mirror(view) == 0 and not view.is_dirty()
            and view.is_scratch() and not line(view))


@row(121)
def _():
    # T1-T6: a clean restore with a list is Sublime's drop. Revert:
    # judge_restored a no-op (Ja 3 -> 4; Nein the declined mark back). Also
    # pins plugin_loaded's judge (W1): nothing else judges at a restart.
    for answer in ("ja", "nein"):
        if answer == "ja":
            path, before = written_once("restored ja.pdf")
        else:
            path = copy_of("restored nein.pdf")
            before = annots(path)
        new_host()
        view = sublime_restored(path, marks=1, dirty=False)
        rebuilt()
        wait_for(lambda: loaded(view))
        gone = dropped(view)
        menu_save(view)
        run_for(1500)
        check("row 121: a clean restore with a list (%s): dropped, no dot, "
              "and the next save writes nothing" % answer,
              gone and annots(path) == before,
              "dropped=%s mirror=%d dirty=%s %d -> %d" % (
                  gone, mirror(view), view.is_dirty(), before,
                  annots(path)))
        reset()


@row(122)
def _():
    # T5, T7, T9, T15-T17, T21: a dirty restore is hot exit's keep. Revert:
    # is_dirty() not read: the arm holding the PDF's bytes (T21: the box's
    # Reload, RC-K4(2)) is dropped; the page-line arm stands on the content.
    for shape in ("page lines", "the PDF's bytes"):
        path = copy_of("kept dirty %s.pdf" % shape)
        before = annots(path)
        new_host()
        view = sublime_restored(
            path, marks=1, dirty=True,
            text=None if shape == "page lines" else read(path).decode(
                "latin-1"))
        rebuilt()
        wait_for(lambda: loaded(view))
        kept = unwritten(view) == 1 and view.is_dirty()
        ctrl_s(view)
        run_for(1500)
        check("row 122: a dirty restore (%s): kept, dirty, written once"
              % shape, kept and annots(path) == before + 1,
              "kept=%s %d -> %d" % (kept, before, annots(path)))
        reset()


@row(123, ORDERS)
def _(route, order):
    # T18, T20: v3.10's first load over an older PdfPane's live tab, clean
    # over its list (8c97e84's B17): its buffer is PdfPane's text, so it is
    # never judged. Revert: the content sign off (both dropped); as
    # "anything but newlines" (the decoy arm dropped).
    for shape in ("page lines", "the find decoy"):
        path = copy_of("older %s.pdf" % shape)
        view, viewer = open_tab(path)
        mark(viewer)
        if shape == "the find decoy":
            view.buf.text = " %PDF-1.7 search" + view.buf.text
        view.buf.modified = False
        restart()                       # a first load, its set new
        check("row 123: an unseen live tab holding %s, clean over a list: "
              "kept" % shape, mirror(view) == 1, "mirror=%d" % mirror(view))
        reset()


@row(124, ORDERS)
def _(route, order):
    # T19 / A6: a reload judges nothing a host has seen, even a tab whose
    # buffer Sublime re-read clean (Revert). The tab is seen because
    # prepare_view said so. Revert: the seen set per module (R4), or
    # prepare_view not calling seen (W4).
    path = copy_of("reverted.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    view.buf.text = read(path).decode("latin-1")
    view.buf.modified = False
    reloaded(124, route, order)         # a plugin reload, the same host
    check("row 124: a reload over a seen tab holding the file's bytes, "
          "clean: kept", mirror(view) == 1, "mirror=%d" % mirror(view))


SAVE_ROUTES = {
    "ctrl+s": ctrl_s,
    "File > Save": menu_save,
    "Save All": lambda view: save_all_by_api(view.win),
    "a plugin's save": lambda view: view.run_command("save"),
}


def read_back_ends(view, viewer, route):
    """A save by `route`, then the read-back to its end: (started, ended,
    the read's bytes landed in between, the buffer ours again)."""
    reads = view.buf.reads
    SAVE_ROUTES[route](view)
    started = V.reading_back(view)
    run_for(2500)                       # Sublime's re-read, and the poll's
    ended = not V.reading_back(view)
    return (started, ended, view.buf.reads > reads,
            view.buf.state == ("read", view.file_name())
            and viewer.buffer_is_ours())


@row(125)
def _():
    # T12 under v3.13 (VI): right after a completed save Sublime reads the
    # PDF back (the read-back, at the put-back), on every route. A
    # read-only buffer's later reads raise no event (rule 1), and ctrl+s's
    # Revert, inside its command, reads nothing (rule 2): its bytes come
    # with Sublime's own re-read. The read-back ends where write_buffer
    # takes the bytes out, and a mark then makes the tab dirty at once over
    # a state that is the PDF's -- no box (row 140). Revert: the end at
    # on_load again (14.22.7's Y1: the read-back never ends after the
    # first read).
    for route in SAVE_ROUTES:
        path = copy_of("marked after %s.pdf" % route.replace(">", ""))
        view, viewer = open_tab(path)
        mark(viewer)
        started, ended, read, ours = read_back_ends(view, viewer, route)
        mark(viewer)
        check("row 125: %s: the save reads the PDF back; it ends where its "
              "bytes are taken out; then a mark: dirty at once" % route,
              started and ended and read and ours and view.is_dirty(),
              "started=%s ended=%s read=%s ours=%s dirty=%s" % (
                  started, ended, read, ours, view.is_dirty()))
        reset()
    # M1: a Save As whose copy cannot be written is refused before
    # Sublime's write (v3.13, VIII), and K0 runs at its on_post_save before
    # anything snapshots it.
    path = copy_of("save as fails.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(os.path.dirname(path), "a failed copy.pdf")
    view.buf.name = target
    BACKEND.write_fails = OSError(13, "Permission denied")
    try:
        menu_save(view)
        run_for(200)
        dirty = view.is_dirty()
    finally:
        BACKEND.write_fails = None
    check("row 125: M1, Save As whose copy fails: refused, dirty, the mark "
          "pending", dirty and unwritten(view) == 1,
          "dirty=%s pending=%d" % (dirty, unwritten(view)))


@row(126)
def _():
    # The touch: one change Sublime counts, read-only lifted around it and
    # restored, the text as it was, inside the find's busy guard (L2).
    # Revert: the read-only lift off (R6: refused, clean), the guard off.
    path = copy_of("touched.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    ctrl_s(view)
    run_for(2500)                       # the read-back ends first (VI)
    view.buf.modified = False
    text, seen_busy = view.buf.text, []
    real = view.run_command

    def spy(name, args=None):
        if name == "pdf_pane_touch":
            seen_busy.append((viewer.is_busy, view.buf.read_only))
        return real(name, args)
    view.run_command = spy
    try:
        mark(viewer)
    finally:
        view.run_command = real
    check("row 126: the touch: dirty, the text unchanged, read-only again, "
          "inside busy() with read-only lifted",
          view.is_dirty() and view.buf.text == text and view.buf.read_only
          and seen_busy == [(True, False)], repr(seen_busy))


@row(127)
def _():
    # T8, the accepted boundary, pinned both ways: a crash just after a save
    # restores the written list DIRTY; it is kept and the next save writes
    # the mark again. A change either way fails it.
    path, before = written_once("crashed after.pdf")
    new_host()
    view = sublime_restored(path, marks=1, dirty=True)
    rebuilt()
    wait_for(lambda: loaded(view))
    ctrl_s(view)
    run_for(1500)
    check("row 127: [boundary, accepted] the crash after a save: kept, and "
          "written a second time", annots(path) == before + 1,
          "%d -> %d" % (before, annots(path)))


@row(129)
def _():
    # v3.11, H1: the window's close button, the last window's (hot exit
    # off) and Quick Switch reach no command hook. Ja's save cannot write
    # the marks (read-only; still loading; a kept tab): refused, one box,
    # the window stays, dirty, the marks pending, the line. Revert: the
    # refusal only while a close is in flight (v3.10): the save goes on,
    # the window closes, and the reopen is dropped -- lost (V310-9).
    for cause in ("read-only", "loading", "not open"):
        if cause == "read-only":
            path = copy_of("closed window ro.pdf")
            view, viewer = open_tab(path)
            mark(viewer)
            read_only(path)
        elif cause == "loading":
            path = copy_of("closed window loading.pdf")
            original, viewer = open_tab(path)
            mark(viewer)
            view = clone(original)
            BACKEND.gate.clear()        # the heir's load is held
            close(original, "nein")
            sublime.drain()
        else:
            path, view, _ = kept_heir("closed window kept.pdf")
        WIN.active = view
        del BOXES[:]
        stayed = not close_all(WIN, None)
        check("row 129: hookless window close, Ja, %s: refused, one box, "
              "the window stays, dirty, the mark kept, the line" % cause,
              stayed and view.valid and len(BOXES) == 1 and view.is_dirty()
              and unwritten(view) == 1 and line(view),
              "stayed=%s boxes=%d dirty=%s pending=%d %r" % (
                  stayed, len(BOXES), view.is_dirty(), unwritten(view),
                  line(view)))
        BACKEND.gate.set()
        writable(path)
        reset()


@row(130)
def _():
    # M3: a restored tab still loading at plugin_loaded is not judged, not
    # seen and not attached; its on_load judges it, then attaches it.
    # Revert: the loading skip off (judged on an empty buffer: the content
    # says PdfPane's, the stale list is kept -- as 8c97e84).
    path, before = written_once("loading at start.pdf")
    new_host()
    view = sublime_restored(path, marks=1, dirty=False, text="")
    view.buf.loading = True
    V.judge_all()
    rebuilt()
    waited = (mirror(view) == 1 and V.for_view(view) is None
              and view.id() not in V._tried)
    view.buf.text = read(path).decode("latin-1")
    view.buf.loading = False
    L.on_load(view)
    wait_for(lambda: loaded(view))
    gone = dropped(view)
    menu_save(view)
    run_for(1500)
    check("row 130: M3, restored clean and still loading: left to its "
          "on_load, then dropped and attached; the next save writes nothing",
          waited and gone and loaded(view) and annots(path) == before,
          "waited=%s dropped=%s %d -> %d" % (waited, gone, before,
                                             annots(path)))


@row(132)
def _():
    # S-B with a slow read (a large PDF): a mark lands while Sublime still
    # reads the PDF back after a save. K0 waits until the read's bytes are
    # taken out (VI), so the buffer is clean when Sublime checks it (a
    # silent reload, no box), and dirty after. Revert: K0 not deferred while reading (X3: the touch
    # meets the decoy's state -- the box).
    path = copy_of("large read.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    run_for(2000)                       # the open's own checks are over
    READ_MS[0] = 3000                   # the read outlasts Sublime's check
    ctrl_s(view)
    run_for(500)
    mark(viewer)                        # by the API, past the commands' hold
    mid = view.is_dirty()
    run_for(4000)
    check("row 132: a mark during a slow read-back: clean until its bytes "
          "are taken out, then dirty; no \"changed on disk\" box",
          not mid and view.is_dirty() and unwritten(view) == 1 and not CHANGED,
          "mid=%s dirty=%s changed=%r" % (mid, view.is_dirty(), CHANGED))


@row(133)
def _():
    # F2 (his decision): Save As of a read-only marked PDF writes a WRITABLE
    # copy, so the mark is written. Revert: the copy keeps the mode (X5).
    path = copy_of("read only original.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    read_only(path)
    target = os.path.join(os.path.dirname(path), "a writable copy.pdf")
    view.buf.name = target
    menu_save(view)
    run_for(200)
    check("row 133: F2, Save As of a read-only PDF: a writable copy holding "
          "the mark; the tab on the copy, clean, no box",
          annots(target) == before + 1 and os.access(target, os.W_OK)
          and view.file_name() == target and not view.is_dirty()
          and not BOXES,
          "%d -> %d writable=%s dirty=%s" % (
              before, annots(target), os.access(target, os.W_OK),
              view.is_dirty()))
    writable(path)


@row(134)
def _():
    # VIII (v3.13): a Save As whose copy cannot be written fails before
    # Sublime writes the target: refused, one box naming the target,
    # nothing at the target, back on the document, dirty, the line naming
    # the target, no "changed on disk" (row 140). Revert: the copy after
    # Sublime's write (14.22.7's Y3: Sublime's page lines at the target,
    # and no box).
    path = copy_of("copy fails.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(os.path.dirname(path), "copy that fails.pdf")
    view.buf.name = target
    BACKEND.write_fails = OSError(28, "No space left on device")
    del BOXES[:]
    try:
        menu_save(view)
    finally:
        BACKEND.write_fails = None
    run_for(2500)
    said = line(view)
    check("row 134: VIII, a Save As whose copy fails: refused, one box "
          "naming the target, nothing there, back on the document, dirty, "
          "the line naming the target",
          BOXES == [target] and not os.path.exists(target)
          and "copy that fails.pdf" in said and view.file_name() == path
          and view.is_dirty() and unwritten(view) == 1,
          "boxes=%r there=%s %r dirty=%s" % (
              [os.path.basename(b or "") for b in BOXES],
              os.path.exists(target), said, view.is_dirty()))


@row(135)
def _():
    # Row 907 of the v3.11 attack: Save As of a kept tab failed with no
    # word. Now it fails visibly: refused, one box (naming the target),
    # the "not open" line, back on the document, dirty, nothing at the
    # target. Revert: the old divert (X7: no box, no line, and K0's dirty
    # put-back over the decoy's state -- "changed on disk").
    path, heir, _ = kept_heir("kept save as.pdf")
    target = os.path.join(os.path.dirname(path), "kept copy.pdf")
    heir.buf.name = target
    del BOXES[:]
    menu_save(heir)
    run_for(200)
    check("row 135: Save As of a kept tab: refused, one box, the \"not "
          "open\" line, back on the document, dirty, nothing at the target",
          len(BOXES) == 1 and "is not open in this tab" in line(heir)
          and heir.file_name() == path and heir.is_dirty()
          and not os.path.exists(target),
          "boxes=%d %r name=%s" % (len(BOXES), line(heir),
                                   os.path.basename(heir.file_name() or "")))


@row(136)
def _():
    # The hold: a mark command while Sublime reads the PDF back does
    # nothing but say so; once the read's bytes are taken out it works --
    # on ctrl+s (the bytes by Sublime's re-read, no event) and on File >
    # Save (the Revert's read, no event). Revert: the end at on_load again
    # (14.22.7's Y1: held for ever), or the commands' guard off (X4: the
    # undo runs mid-read).
    for route in ("ctrl+s", "File > Save"):
        path = copy_of("held undo %s.pdf" % route.replace(">", ""))
        view, viewer = open_tab(path)
        mark(viewer)
        SAVE_ROUTES[route](view)
        reading = V.reading_back(view)
        del STATUS[:]
        P.PdfPaneUndoMarkCommand(view).run(None)
        held = (reading and not viewer.pending
                and any("being read back" in m for m in STATUS))
        run_for(2500)
        P.PdfPaneUndoMarkCommand(view).run(None)
        check("row 136: %s: a mark command during a read-back waits (the "
              "line); once its bytes are taken out it runs" % route,
              held and len(viewer.pending) == 1
              and viewer.pending[0].op == "remove",
              "held=%s pending=%r" % (held, [m.op for m in viewer.pending]))
        reset()


# ------------------------------------------- X: ctrl+s is synchronous

def undo_key(view, command="undo"):
    """ctrl+z, or Edit > Undo from the menu: `undo` reaches on_text_command,
    which hands a PdfPane tab its mark's undo (V312-3 measured the menu's)."""
    instead = L.on_text_command(view, command, {})
    if instead and instead[0] == "pdf_pane_undo_mark":
        P.PdfPaneUndoMarkCommand(view).run(None)
    sublime.drain()


@row(145)
def _():
    # X (v3.14; C-4 gone): ctrl+s runs Sublime's save with no arguments,
    # so its on_post_save runs inside the command and input given meanwhile
    # waits until after on_post_text_command: nothing runs between the
    # save's hooks (A1's rule). Its read-back's Revert, inside the command,
    # reads nothing (rule 2); issued again at on_post_text_command, the read
    # ends within 300 ms (P21) instead of at Sublime's own re-read 1.5 s
    # later. Revert: save {"async": true} again (Y4': the input lands in
    # the gap), or no Revert at on_post_text_command.
    path = copy_of("synchronous ctrl+s.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    saves = []
    real = view.run_command

    def spy(name, args=None):
        if name == "save":
            saves.append(args)
        return real(name, args)
    view.run_command = spy
    seen = []
    during(lambda: seen.extend(e[0] for e in LOG))
    del LOG[:]
    try:
        ctrl_s(view)
    finally:
        view.run_command = real
    run_for(300)
    check("row 145: ctrl+s saves with no arguments, the input after its "
          "post, the read re-issued and over within 300 ms",
          saves == [None] and seen[-1:] == ["post"]
          and not V.reading_back(view) and annots(path) == before + 1,
          "saves=%r input after %r reading=%s %d -> %d" % (
              saves, seen, V.reading_back(view), before, annots(path)))


@row(141)
def _():
    # V312-1's and V312-3's symptom: a mark, ctrl+s, the read, then a new
    # mark, and ctrl+z (or Edit > Undo from the menu): the new mark comes
    # off. Revert: the end at on_load again (14.22.7's Y1: the read-back
    # never ends, and the undo waits for ever).
    path = copy_of("undo after a save.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    ctrl_s(view)
    written = annots(path)
    run_for(2500)
    mark(viewer)
    del STATUS[:]
    undo_key(view)
    check("row 141: after a save and its read, ctrl+z takes the new mark "
          "off (and Edit > Undo, the same command)",
          not viewer.pending and annots(path) == written
          and not any("being" in m for m in STATUS),
          "pending=%r %r" % ([m.op for m in viewer.pending], STATUS[-1:]))


# ------------------------------------------------ G': one record per buffer

def flush_fails(path):
    """A writable PDF whose flush fails for a cause the file does not show:
    IX's refusal with PdfPane's own hold the only thing between Sublime's
    write and the PDF -- the case a hold released too early would expose."""
    BACKEND.write_fails = OSError(5, "the flush failed (the probe)")


DECOYS = ("pdfpane-save-", "pdfpane-saveas-")     # a decoy, a Save As copy


def landed_on(path, before):
    """Did a write of Sublime's land on the PDF (it no longer reads as the
    PDF it was)?"""
    return wrote_over(path) or read(path) != before


@row(148, ORDERS)
def _(route, order):
    # The hold released on every exit of a save (A12c), and by no unload:
    # (a) the save's own on_post_save; (b) a reload while the post is
    # withheld (UNREAL: withheld) releases nothing -- C-32's belt is gone,
    # since an unload can come inside a save's gap (SUB+ S-3, K-2); the
    # hold stays open until the process exits; (c) a save inside the gap
    # of another -- the outer post coming first -- only at the buffer's
    # LAST post, so the inner write still meets the hold. Revert: the belt
    # kept (b); the release at the first post (Z3: the inner write lands
    # on the PDF).
    path = copy_of("released at the post.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    flush_fails(path)
    try:
        menu_save(view)
    finally:
        BACKEND.write_fails = None
    check("row 148: (a) a refusal's hold ends at its own on_post_save",
          not ours() and not V.SAVES and BOXES == [path],
          "holds=%s records=%d" % (ours(), len(V.SAVES)))
    reset()
    path = copy_of("released at the unload.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    flush_fails(path)
    try:
        menu_save(view, withhold_post=True)
    finally:
        BACKEND.write_fails = None
    held = ours()
    reloaded(148, route, order)
    check("row 148: (b) UNREAL option, the post withheld: after "
          "plugin_unloaded the hold is still open", held and ours() == held,
          "before=%s after=%s" % (held, ours()))
    V.SAVES.clear()
    reset()
    path = copy_of("released at the last post.pdf")
    before = read(path)
    view, viewer = open_tab(path)
    mark(viewer)
    flush_fails(path)
    nested_save(view, post_first=True)
    try:
        menu_save(view)
    finally:
        BACKEND.write_fails = None
    check("row 148: (c) a save inside a save's gap, the outer post first: "
          "the hold kept for the inner write, released at the last post",
          NESTED == [False] and not landed_on(path, before) and not ours()
          and not V.SAVES and view.is_dirty() and unwritten(view) == 1,
          "nested=%r landed=%s holds=%s" % (NESTED, landed_on(path, before),
                                            ours()))


@row(156)
def _():
    # G' (A2/C6): a refused save of a writable PDF under IX, and a nested
    # save in its gap -- from the same view, or from a clone (Default's
    # quiet save on either) -- in both post orders: every hold is closed only
    # after the buffer's last on_post_save, the DELETE open succeeds then,
    # no decoy is left, the PDF is unchanged. Revert: one record per view
    # (Z11: the clone's save is a record of its own, and the original's
    # post releases the hold under the clone's write).
    for source in ("the same view", "a clone"):
        for post_first in (False, True):
            reset()
            path = copy_of("nested %s %s.pdf" % (source, post_first))
            before = read(path)
            view, viewer = open_tab(path)
            mark(viewer)
            inner = clone(view) if source == "a clone" else view
            flush_fails(path)
            seen = []
            OTHER.plant["on_post_save"] = lambda v: seen.append(
                (len(ours()), bool(V.SAVES)))
            nested_save(inner, post_first=post_first)
            try:
                menu_save(view)
            finally:
                BACKEND.write_fails = None
            try:
                WINAPI.CloseHandle(WINAPI.CreateFile(path, DELETE, 7, 0, 3,
                                                     0, 0))
                opens = True
            except OSError:
                opens = False
            left = [n for n in os.listdir(TEMP) if n.startswith(DECOYS)]
            last = seen[-1] if seen else None
            check("row 156: a nested save from %s, %s: every hold closed "
                  "only after the last post, the PDF unchanged, no decoy" % (
                      source, "the outer post first" if post_first else
                      "the inner post first"),
                  NESTED == [False] and all(n and r for n, r in seen[:-1])
                  and last == (0, False) and opens and not left
                  and not landed_on(path, before) and view.is_dirty(),
                  "posts saw %r nested=%r opens=%s left=%s" % (
                      seen, NESTED, opens, left))


@row(157)
def _():
    # G' (B5, A's note): two keyed views of one buffer, twin A's pre first
    # (R3), the marks A's (the second Viewer's own marks are out of scope,
    # PLAN2 G3 (a)). Under IX twin B's pre takes a hold of its own and does
    # not divert: the save stays refused, nothing reaches the PDF. Under a
    # Save As it makes no second copy: one copy lands. Revert: every pre
    # does the work (Z12: B diverts off the held PDF; B writes a second
    # copy).
    path = copy_of("twins refused.pdf")
    before = read(path)
    a, wa = open_tab(path)
    b, wb = twin(a)
    mark(wa)
    read_only(path)
    names = []
    OTHER.plant["on_pre_save"] = lambda v: names.append(v.file_name())
    went = menu_save(a)
    tried, landed = writes_at(path)
    check("row 157: twins under IX: B's pre holds and does not divert; "
          "refused, the PDF unchanged",
          not went and names == [path, path] and tried and not landed
          and read(path) == before and not ours() and unwritten(a) == 1,
          "names=%r writes=%d/%d holds=%s" % (
              [os.path.basename(n or "") for n in names], landed, tried,
              ours()))
    writable(path)
    reset()
    path = copy_of("twins save as.pdf")
    a, wa = open_tab(path)
    b, wb = twin(a)
    before = annots(path)
    mark(wa)
    target = os.path.join(os.path.dirname(path), "the twins' copy.pdf")
    a.buf.name = target
    copies = []
    for viewer in (wa, wb):
        real = viewer.write_copy
        viewer.write_copy = (lambda into, sizes=None, real=real:
                             copies.append(into) or real(into, sizes))
    menu_save(a)
    run_for(2500)
    check("row 157: twins' Save As: one copy, landed at the target with "
          "the mark", len(copies) == 1 and annots(target) == before + 1
          and annots(path) == before and not BOXES,
          "copies=%d %d -> %d" % (len(copies), before, annots(target)))


@row(168)
def _():
    # 14.23.17.3: the work is bound to the KEYED view's pre, not to the
    # first entry. UNREAL option (a dragged tab, unmeasured): the clone's
    # pre comes first. A marked tab's save still writes its mark once; a
    # refusal is still refused at the PDF. Revert: the first entry does the
    # work (the clone's pre, which knows no PDF, takes the work and does
    # nothing; the keyed pre only protects).
    path = copy_of("clone first.pdf")
    view, viewer = open_tab(path)
    other = clone(view)
    before = annots(path)
    mark(viewer)
    CLONE_FIRST[0] = True
    menu_save(view)
    run_for(2500)
    check("row 168: UNREAL option, the clone's pre first: the keyed pre's "
          "work, the mark written once",
          annots(path) == before + 1 and is_pdf(path) and not viewer.pending
          and not BOXES and other.valid,
          "%d -> %d boxes=%d" % (before, annots(path), len(BOXES)))
    reset()
    path = copy_of("clone first refused.pdf")
    view, viewer = open_tab(path)
    clone(view)
    original = read(path)
    mark(viewer)
    read_only(path)
    CLONE_FIRST[0] = True
    went = menu_save(view)
    tried, landed = writes_at(path)
    check("row 168: UNREAL option, the clone's pre first: a refusal still "
          "at the PDF under its hold",
          not went and tried and not landed and read(path) == original
          and not ours() and unwritten(view) == 1,
          "writes=%d/%d holds=%s" % (landed, tried, ours()))
    writable(path)


@row(160)
def _():
    # G rule 6 kept for G' (A12b): a raise in the finish at the last
    # on_post_save -- planted once in its K0, and once in its put-back --
    # still removes the record, closes every handle, removes the decoy,
    # and a refusal stays refused. Revert: no try/finally (Z15).
    for plant, cause in (("keep_dirty", "refused"),
                         ("_undivert", "diverted")):
        reset()
        path = copy_of("raise in the finish %s.pdf" % plant)
        view, viewer = open_tab(path)
        mark(viewer)
        if cause == "refused":
            flush_fails(path)
        target = V if plant == "keep_dirty" else L
        real = getattr(target, plant)
        fired = []

        def once(*args, **kwargs):
            if not fired:
                fired.append(plant)
                raise RuntimeError("planted in the finish (the probe)")
            return real(*args, **kwargs)
        setattr(target, plant, once)
        try:
            went = menu_save(view)
        finally:
            setattr(target, plant, real)
            BACKEND.write_fails = None
        raised = list(RAISED)
        del RAISED[:]
        left = [n for n in os.listdir(TEMP) if n.startswith(DECOYS)]
        refused = (not went and unwritten(view) == 1
                   if cause == "refused" else went)
        check("row 160: a raise in the finish (%s, %s): the record gone, "
              "every handle closed, no decoy, %s" % (
                  plant, cause, "still refused" if cause == "refused"
                  else "the save done"),
              fired and raised == [("on_post_save", view.id())]
              and not V.SAVES and not ours() and not left and refused,
              "raised=%r records=%d holds=%s left=%s" % (
                  raised, len(V.SAVES), ours(), left))
        view.buf.name = path            # the put-back the raise skipped


@row(162)
def _():
    # C9 (A12): a read-back landing inside a later save's gap ends only the
    # read-back; the marks stay held until that save's on_post_save. Save
    # 1 writes a mark and starts its read-back; save 2 (File > Save) comes
    # before the read; the read lands in save 2's gap. There a mark command
    # is refused "being saved"; after save 2 (and its own read-back) it
    # runs. Revert: one record for
    # both phases (Z17: the read's end ends the save's hold).
    path = copy_of("read in a later gap.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    menu_save(view)                     # save 1, its read-back pending
    run_for(READ_MS[0] + 1)             # its bytes land; no poll yet
    reading = (view.buf.bid in V._reading
               and view.buf.text.startswith("%PDF"))
    seen = []

    def in_the_gap():
        run_for(500)                    # the poll takes the bytes out
        landed = view.buf.bid not in V._reading
        del STATUS[:]
        P.PdfPaneUndoMarkCommand(view).run(None)
        seen.append((landed, list(viewer.pending),
                     any("being saved" in m for m in STATUS)))
    during(in_the_gap)
    menu_save(view)                     # save 2
    run_for(2500)                       # and its own read-back
    P.PdfPaneUndoMarkCommand(view).run(None)
    landed, pending, said = seen[0] if seen else (None, None, None)
    check("row 162: a read-back landing in a later save's gap: the mark "
          "held until that save's post, then it runs",
          reading and landed and pending == [] and said
          and len(viewer.pending) == 1 and viewer.pending[0].op == "remove",
          "reading=%s in the gap: landed=%s pending=%r said=%s after=%r" % (
              reading, landed, pending, said,
              [m.op for m in viewer.pending]))


@row(149)
def _():
    # X (v3.14): in the gap of File > Save, Save All and a Save As, where
    # their input runs (A1's order), a mark command (ctrl+z) is refused
    # with the line "being saved"; so is Discard in a refused save's gap.
    # What is booked equals what was written; no C (row 140). Revert: the
    # hold from the put-back only (Z4, v3.13: the undo runs in the gap and
    # touches the tab dirty over the decoy's state -- C).
    for route in ("File > Save", "Save All", "a Save As"):
        reset()
        path = copy_of("gap %s.pdf" % route.replace(">", ""))
        view, viewer = open_tab(path)
        before = annots(path)
        mark(viewer)
        into = path
        if route == "a Save As":
            into = os.path.join(os.path.dirname(path), "gap copy.pdf")
            view.buf.name = into
        seen = []

        def press(view=view, viewer=viewer):
            del STATUS[:]
            held = list(viewer.pending)
            P.PdfPaneUndoMarkCommand(view).run(None)
            seen.append((viewer.pending == held,
                         any("being saved" in m for m in STATUS)))
        during(press)
        if route == "Save All":
            close_all(WIN, "save_all")
        else:
            menu_save(view)
        run_for(2500)
        unchanged, said = seen[0] if seen else (None, None)
        check("row 149: X, ctrl+z in the gap of %s: refused \"being "
              "saved\"; booked equals written" % route,
              unchanged and said and annots(into) == before + 1
              and not viewer.pending and not view.is_dirty(),
              "in the gap: unchanged=%r said=%s; %d -> %d pending=%d "
              "dirty=%s" % (unchanged, said, before, annots(into),
                            len(viewer.pending), view.is_dirty()))
    # And the two tasks that change the list after their command returned
    # (14.23.4, step 10): a note's commit -- its panel opened before the
    # save, Enter pressed in the gap -- is refused "being saved", and the
    # panel comes back with what he typed, which a later Enter commits; a
    # highlight whose page read completes in the gap is refused alike.
    # Revert: no hold check in the commit, or in _highlight_done (a mark
    # in the gap).
    for task in ("a note's commit", "a highlight's completion"):
        for route in ("File > Save", "Save All", "a Save As"):
            reset()
            path = copy_of("gap %s %s.pdf" % (task.replace("'", ""),
                                              route.replace(">", "")))
            view, viewer = open_tab(path)
            before = annots(path)
            mark(viewer)
            if task == "a note's commit":
                open_note(view, viewer)
            into = path
            if route == "a Save As":
                into = os.path.join(os.path.dirname(path), "gap copy.pdf")
                view.buf.name = into
            seen = []

            def press(viewer=viewer, task=task):
                del STATUS[:]
                held = list(viewer.pending)
                if task == "a note's commit":
                    PANELS.answer("typed in the gap")
                else:
                    viewer._highlight_done(0, ("word", ELSEWHERE), None)
                seen.append((viewer.pending == held,
                             any("being saved" in m for m in STATUS)))
            during(press)
            if route == "Save All":
                close_all(WIN, "save_all")
            else:
                menu_save(view)
            run_for(2500)
            unchanged, said = seen[0] if seen else (None, None)
            back = (task != "a note's commit" or PANELS.up is not None
                    and PANELS.widgets[-1].text == "typed in the gap")
            check("row 149: X, %s in the gap of %s: refused \"being "
                  "saved\"%s; booked equals written" % (
                      task, route, ", the panel back with the typed text"
                      if task == "a note's commit" else ""),
                  unchanged and said and back and annots(into) == before + 1
                  and not viewer.pending and not view.is_dirty(),
                  "in the gap: unchanged=%r said=%s back=%s; %d -> %d "
                  "pending=%d dirty=%s" % (unchanged, said, back, before,
                                           annots(into), len(viewer.pending),
                                           view.is_dirty()))
            if task == "a note's commit":
                PANELS.answer(PANELS.widgets[-1].text)
                now = V.for_view(view)
                check("row 149: and after %s, Enter commits the typed note"
                      % route,
                      [(m.op, m.annot.kind, m.annot.contents)
                       for m in now.pending]
                      == [("add", "Text", "typed in the gap")],
                      repr([(m.op, m.annot.kind) for m in now.pending]))
    # ctrl+y and the context menu's Remove in the gap (review F4): refused
    # "being saved", nothing put back or removed; what is written is the
    # one pending mark. Revert: either command's hold guard off (the
    # undone mark comes back pending, or the saved note is queued for
    # removal, in the gap).
    for command in ("ctrl+y", "Remove"):
        for route in ("File > Save", "Save All", "a Save As"):
            reset()
            path = copy_of("gap %s %s.pdf" % (command.replace("+", " "),
                                              route.replace(">", "")))
            if command == "Remove":
                saved_notes(path, ["keep me"])
            view, viewer = open_tab(path)
            annots_ready(viewer)
            before = annots(path)
            mark(viewer)
            if command == "ctrl+y":
                viewer.add_pending(R.PageAnnotation(
                    0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))
                P.PdfPaneUndoMarkCommand(view).run(None)
            into = path
            if route == "a Save As":
                into = os.path.join(os.path.dirname(path), "gap copy.pdf")
                view.buf.name = into
            seen = []

            def press(view=view, viewer=viewer, command=command):
                del STATUS[:]
                held = list(viewer.pending)
                if command == "ctrl+y":
                    P.PdfPaneRedoMarkCommand(view).run(None)
                else:
                    remove = P.PdfPaneRemoveHereCommand(view)
                    note = record_of(viewer, "keep me")
                    remove._annot_under = lambda event: (viewer, note)
                    remove.run(None, {"x": 0.0, "y": 0.0})
                seen.append((viewer.pending == held,
                             any("being saved" in m for m in STATUS)))
            during(press)
            if route == "Save All":
                close_all(WIN, "save_all")
            else:
                menu_save(view)
            run_for(2500)
            unchanged, said = seen[0] if seen else (None, None)
            kept = command != "Remove" or "keep me" in notes_in(into)
            check("row 149: X, %s in the gap of %s: refused \"being saved\", "
                  "nothing changed; booked equals written" % (command, route),
                  unchanged and said and kept and annots(into) == before + 1
                  and not viewer.pending and not view.is_dirty(),
                  "in the gap: unchanged=%r said=%s kept=%s; %d -> %d "
                  "pending=%d dirty=%s" % (unchanged, said, kept, before,
                                           annots(into), len(viewer.pending),
                                           view.is_dirty()))
    reset()
    path = copy_of("gap discard.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    seen = []

    def discard():
        del STATUS[:]
        P.PdfPaneDropPendingCommand(view).run(None)
        seen.append((len(viewer.pending),
                     any("being saved" in m for m in STATUS)))
    during(discard)
    menu_save(view)
    count, said = seen[0] if seen else (None, None)
    check("row 149: X, Discard in a refused save's gap: refused \"being "
          "saved\", the mark kept",
          count == 1 and said and unwritten(view) == 1 and view.is_dirty(),
          "in the gap: %r %s; pending=%d" % (count, said, unwritten(view)))
    writable(path)


@row(152)
def _():
    # 14.23.17.11: on_pre_close touches no open record. (a) The measured
    # order: a close given in the gap comes after the post (ctrl+w and the
    # tab's x, with and without a clone): the post finished the record, and
    # nothing of the save is left; a clone is named at the PDF. (b) UNREAL
    # option, a close before Sublime's write: on_pre_close leaves the
    # record, its hold and its decoy; the write lands on the decoy (a
    # completed save) or fails at the held PDF (a refusal), and the post
    # then finishes it. Revert: the plants' on_pre_close release and
    # cleanup (db8c669, fe836d3): in (b) the refusal's write then lands on
    # the unheld PDF. (b) runs without a clone: closed before the write, the
    # original hands the buffer to its clone, whose attach names it at the
    # PDF again before that write (build314's REPORT: a finding on that
    # unmeasured order, not a row).
    for before_write in (False, True):
        for kind in ("completed", "refused"):
            for with_clone in (False,) if before_write else (False, True):
                for command in ("close", None):
                    reset()
                    path = copy_of("closed %s %s %s %s.pdf" % (
                        before_write, kind, with_clone, command))
                    before = read(path)
                    view, viewer = open_tab(path)
                    other = clone(view) if with_clone else None
                    mark(viewer)
                    if kind == "refused":
                        flush_fails(path)
                    CLOSE_BEFORE_POST[0] = before_write
                    if before_write:
                        EARLY.append(lambda view=view, command=command:
                                     close(view, "nein", command=command))
                    else:
                        close_in_gap(view, "nein")
                    try:
                        menu_save(view)
                    finally:
                        BACKEND.write_fails = None
                    run_for(2500)
                    tried, landed = writes_at(path)
                    left = [n for n in os.listdir(TEMP)
                            if n.startswith(DECOYS)]
                    ok = (not view.valid and not V.SAVES and not ours()
                          and not left
                          and (other is None or other.file_name() == path)
                          and (read(path) != before) == (kind == "completed")
                          and not landed)
                    check("row 152: %s, %s save, %s clone, %s: nothing of "
                          "the save left%s" % (
                              "[UNREAL option] a close before the write"
                              if before_write else "a close in the gap",
                              kind, "a" if with_clone else "no",
                              "ctrl+w" if command else "the tab's x",
                              "; the write met the decoy or the hold"
                              if before_write else ""),
                          ok, "valid=%s records=%d holds=%s left=%s "
                          "writes=%d/%d clone=%s" % (
                              view.valid, len(V.SAVES), ours(), left,
                              landed, tried, other.file_name()
                              if other else None))


@row(159)
def _():
    # 159b, C-30 (A12d): the original closed during its read-back with a
    # clone open keeps the read-back; the heir's mark waits for the bytes.
    # Revert: on_pre_close ends the read-back (the heir's undo runs before
    # Sublime's state is the PDF's).
    path = copy_of("heir mid-read.pdf")
    view, viewer = open_tab(path)
    heir = clone(view)
    mark(viewer)
    READ_MS[0] = 3000
    menu_save(view)
    close(view)
    wait_for(lambda: V.for_view(heir) is not None
             and V.for_view(heir).layout is not None)
    sublime.drain()
    held = V.reading_back(heir)
    del STATUS[:]
    P.PdfPaneUndoMarkCommand(heir).run(None)
    early = list(V.for_view(heir).pending)
    said = any("being read back" in m for m in STATUS)
    run_for(4000)
    over = not V.reading_back(heir)
    mark(V.for_view(heir))
    check("row 159: 159b, C-30: the original closed mid-read with a clone "
          "open: the read-back kept, the heir's mark waits for the bytes",
          held and early == [] and said and over and heir.is_dirty(),
          "held=%s early=%r said=%s over=%s dirty=%s" % (
              held, early, said, over, heir.is_dirty()))


@row(169)
def _():
    # G4 (v3.14.3): a one-shot raise at each statement of the opener's
    # on_pre_save -- after the divert, in the hold, in its check, after the
    # retarget, in set_save_status -- with no belt to put anything back
    # (C-8): the save ends refused, never completed;
    # the PDF is never named without a checked hold (each retarget onto it
    # is watched); the PDF unchanged; no hold left after the post. A
    # writable marked PDF whose flush fails, and a read-only one. Revert:
    # the except removed (the save completes at the decoy); a release in a
    # finally (the PDF named and unheld for the write); the retarget onto
    # the PDF before the hold (Y1). And a hold that does not check (a
    # filesystem without share modes, the ineffective fake), a raise after
    # the divert: the T-child, the PDF never named (review F4). Revert: the
    # check removed from _fail_closed (page lines over the PDF).
    plants = ("after the divert", "in the hold", "in the check",
              "after the retarget", "in set_save_status")
    for cause in ("a failed flush", "read-only", "a hold that does not check"):
        for plant in (plants if cause != "a hold that does not check"
                      else ("after the divert",)):
            reset()
            path = copy_of("g4 %s %s.pdf" % (cause, plant))
            before = read(path)
            view, viewer = open_tab(path)
            mark(viewer)
            if cause == "read-only":
                read_only(path)
            else:
                flush_fails(path)
            if cause == "a hold that does not check":
                WINAPI.effective = False
            fired, named = [], []
            real_retarget = view.retarget

            def retarget(name, view=view, real=real_retarget):
                real(name)
                if name == path:
                    named.append(WINAPI.refuses(os.path.realpath(path),
                                                DELETE))
                    if plant == "after the retarget" and not fired:
                        fired.append(plant)
                        raise RuntimeError("planted (the probe)")
            view.retarget = retarget
            restore = []

            def plant_once(target, attribute):
                real = getattr(target, attribute)

                def once(*args, **kwargs):
                    if not fired:
                        fired.append(plant)
                        if plant == "after the divert":
                            real(*args, **kwargs)
                        raise RuntimeError("planted (the probe)")
                    return real(*args, **kwargs)
                setattr(target, attribute, once)
                restore.append((target, attribute, real))
            if plant == "after the divert":
                plant_once(L, "_divert")
            elif plant == "in the hold":
                plant_once(savenet, "hold")
            elif plant == "in the check":
                plant_once(savenet, "holds")
            elif plant == "in set_save_status":
                plant_once(V, "set_save_status")
            try:
                went = menu_save(view)
            finally:
                for target, attribute, real in restore:
                    setattr(target, attribute, real)
                view.retarget = real_retarget
                BACKEND.write_fails = None
                WINAPI.effective = True
            tried, landed = writes_at(path)
            check("row 169: G4, %s, a raise %s: refused, %s, the PDF "
                  "unchanged" % (
                      cause, plant, "at the T-child, the PDF named only at "
                      "the post" if cause == "a hold that does not check"
                      else "never named at the PDF without a checked hold"),
                  # (No hold to check in the T-child's arm: its post puts
                  # the tab back on the PDF after the write.)
                  fired and not went and not landed
                  and (all(named) or cause == "a hold that does not check")
                  and read(path) == before and not ours()
                  and unwritten(view) == 1 and view.is_dirty()
                  and view.file_name() == path and not RAISED,
                  "fired=%s went=%s named-held=%r writes=%d/%d holds=%s "
                  "raised=%r" % (fired, went, named, landed, tried, ours(),
                                 RAISED))
            writable(path)
    # 15d (A39, C-55): a one-shot raise at _refuse's _unlink_decoy (after
    # its retarget, R26's arm), planted so the staticmethod stays one:
    # _fail_closed removes the decoy itself, first, so it is gone when
    # on_pre_save returns -- checked at the model's write -- and after the
    # post. (The rig's plant restored a plain function in the staticmethod's
    # place, so the post's own _unlink_decoy raised TypeError; that, not
    # the design, left R26's empty decoys.) Revert: _fail_closed without
    # the unlink (the decoy present at the model's write).
    global write_file
    for cause in ("a failed flush", "read-only"):
        reset()
        path = copy_of("g4 decoy %s.pdf" % cause)
        before = read(path)
        view, viewer = open_tab(path)
        mark(viewer)
        if cause == "read-only":
            read_only(path)
        else:
            flush_fails(path)
        decoys, at_write, fired = [], [], []
        real_divert, real_write = L._divert, write_file
        kept = P.PdfPaneListener.__dict__["_unlink_decoy"]

        def divert(*a, real=real_divert, **k):
            out = real(*a, **k)
            gap = V.SAVES.get(view.buffer_id())
            decoys.append(gap.decoy if gap is not None else None)
            return out

        def once(gap, kept=kept):
            P.PdfPaneListener._unlink_decoy = kept
            fired.append(True)
            raise RuntimeError("planted (the probe): _unlink_decoy")

        def writing(target, text, in_place=True, real=real_write):
            at_write.append([d for d in decoys if d and os.path.exists(d)])
            return real(target, text, in_place)
        L._divert = divert
        P.PdfPaneListener._unlink_decoy = staticmethod(once)
        write_file = writing
        try:
            went = menu_save(view)
            run_for(500)
        finally:
            P.PdfPaneListener._unlink_decoy = kept
            L._divert = real_divert
            write_file = real_write
            BACKEND.write_fails = None
        left = [d for d in decoys if d and os.path.exists(d)]
        check("row 169: G4, %s, a raise at _refuse's decoy removal: the decoy "
              "gone before Sublime's write and after the post, refused, the "
              "PDF unchanged" % cause,
              fired and decoys and at_write == [[]] and not left
              and not went and read(path) == before and not RAISED,
              "fired=%s decoys=%d at-write=%r left=%r went=%s raised=%r" % (
                  fired, len(decoys), at_write, left, went, RAISED))
        for d in left:
            os.unlink(d)
        writable(path)


# ------------------------------------- VI': what PdfPane last wrote (v3.14)

def replace_pdf(path, source):
    """Another file at `path` (another page count), with an mtime of its
    own, as a recompile leaves it."""
    shutil.copyfile(source, path)
    stamp = os.path.getmtime(path) + 30
    os.utime(path, (stamp, stamp))


def reload_now(viewers, pages):
    """Each Viewer's poll, its file check due (reload_probe's tick), and
    the reload in flight landed: the new Layout installed and written."""
    def landed():
        for viewer in viewers:
            if viewer.n_pages() != pages:
                viewer.last_stat = 0.0
                viewer.poll()
                sublime.drain()
                if viewer.disk[0] == "changed":
                    # A tab with unsaved marks follows Sublime's own Reload
                    # question (the declined-reload rule, his Q2): he
                    # answers Reload.
                    viewer.reload()
        return all(v.n_pages() == pages for v in viewers)
    return wait_for(landed)


def reload_mid_read(name, twins=False, host=False):
    """A completed save, its read-back slowed (a 50 MB read), and in it the
    PDF replaced by one with another page count: every Viewer reloads, and
    each reload installs its Layout and rewrites the buffer. (still reading
    after the reloads, the read-back over after the read, dirty at once
    after a mark then)."""
    path = copy_of(name)
    view, viewer = open_tab(path)
    viewers = [viewer]
    if twins:
        viewers.append(twin(view)[1])
    mark(viewer)
    READ_MS[0] = 3000
    menu_save(view)
    # Laid inside the read-back, directly: since every save's pre clears it
    # and findui lays nothing until X ends (C1, step 8b), only a direct
    # set_suffix puts a host line in a read-back's buffer -- what VI''s
    # record must still hold against (C10).
    laid = not host or viewer.set_suffix(3, "a find's host line") is not None
    started = V.read_back_in_flight(view) and laid and (
        not host or viewer._host is not None)
    replace_pdf(path, SMALL)
    pages = len(REAL.geometry(SMALL))
    reloaded = reload_now(viewers, pages)
    still = V.read_back_in_flight(view)
    run_for(4000)                       # the read lands, and is taken out
    over = not V.reading_back(view)
    mark(viewer)
    return (started, reloaded, still, over, view.is_dirty())


@row(154)
def _():
    # VI' (v3.14): a reload with another page count during a read-back
    # does not end it: the reload's rewrite meets its predecessor's page
    # lines, which PdfPane wrote. The read's bytes still end it, and a mark
    # then makes the tab dirty at once, with no C (row 140). Revert:
    # read_landed against the layout installed now (Z9, v3.13: the reload's
    # rewrite ends the read-back before Sublime has read).
    started, reloaded, still, over, dirty = reload_mid_read(
        "reloaded mid-read.pdf")
    check("row 154: a reload with another page count during a read-back: "
          "kept until the read's bytes; then a mark is dirty at once",
          started and reloaded and still and over and dirty,
          "started=%s reloaded=%s still=%s over=%s dirty=%s" % (
              started, reloaded, still, over, dirty))


@row(155)
def _():
    # The birth read ends at its own on_load (v3.14), when the Viewer's
    # load came first and Sublime's read replaced nothing (the model's
    # variant: SWALLOWED). Nothing is held afterwards, and a mark is dirty
    # at once. Revert: no on_load end (Z10: held for ever).
    path = copy_of("birth swallowed.pdf")
    SWALLOWED[0] = True
    try:
        view, viewer = open_tab(path)
        run_for(15000)
    finally:
        SWALLOWED[0] = False
    held = V.reading_back(view)
    mark(viewer)
    check("row 155: [model variant] a birth read whose bytes never stood in "
          "the buffer: ended at its on_load, nothing held, a mark dirty",
          not held and view.buf.state == ("read", path) and view.is_dirty(),
          "held=%s state=%r dirty=%s" % (held, view.buf.state,
                                         view.is_dirty()))


@row(165)
def _():
    # C10: the same reload with the find panel's host line laid: what
    # PdfPane last wrote includes that line. Revert: the record without
    # the host line (Z20). And 165b, F6: keyed twins, both reloading:
    # twin B's write_buffer during A's read-back does not end it, for the
    # record is the buffer's (_SharedBuffer), not each Viewer's. Revert:
    # the record per Viewer.
    for twins, host, label in ((False, True, "165: the host line laid"),
                               (True, False, "165b: keyed twins")):
        reset()
        started, reloaded, still, over, dirty = reload_mid_read(
            "reloaded mid-read %s.pdf" % label.split(":")[0], twins, host)
        check("row %s: a page-count reload during a read-back does not end "
              "it" % label, started and reloaded and still and over
              and dirty, "started=%s reloaded=%s still=%s over=%s "
              "dirty=%s" % (started, reloaded, still, over, dirty))


# ------------------------------------------- IX: the refusal at the PDF

def refusal_case(name, cause):
    """A marked tab whose save cannot write the marks, for `cause`, with the
    PDF present: (path, the tab, its undo). "read-only" and "held" (another
    program reads it, sharing reading only: a viewer's lock) on a loaded
    tab; "loading" and "not open" on a clone heir (row 129's routes)."""
    path = copy_of(name)
    if cause in ("read-only", "held"):
        view, viewer = open_tab(path)
        mark(viewer)
        if cause == "read-only":
            read_only(path)
        else:
            another_program(path)
    elif cause == "loading":
        original, viewer = open_tab(path)
        mark(viewer)
        view = clone(original)
        BACKEND.gate.clear()            # the heir's load is held
        close(original, "nein")
        sublime.drain()
    else:
        path, view, _ = kept_heir(name)
    WIN.active = view

    def undo():
        BACKEND.gate.set()
        for handle in list(FOREIGN):
            WINAPI.CloseHandle(handle)
            FOREIGN.discard(handle)
        writable(path)
    return path, view, undo


def writes_at(path):
    """Sublime's writes at `path`: (how many were tried, how many landed)."""
    tried = [e for e in LOG if e[0] == "write" and e[1] == path]
    return len(tried), sum(1 for e in tried if e[2])


CLOSE_ROUTES = {
    "ctrl+w": lambda view: close(view, "ja") == "closed",
    "the tab's x": lambda view: close(view, "ja", command=None) == "closed",
    "alt+f4": lambda view: close_all(WIN, "close_window", "ja"),
    "the last window's x": lambda view: close_all(WIN, None, "ja"),
    "Exit": lambda view: close_all(WIN, "exit", "ja"),
}
SAVE_ROUTES_IX = dict(CLOSE_ROUTES, **{
    "File > Save": menu_save,
    "Save All": lambda view: close_all(WIN, "save_all"),
    "a build's Save All": lambda view: save_all_by_api(WIN),
})


@row(146)
def _():
    # IX (v3.14): every route x cause with the PDF present (V312-2's set,
    # and the explicit saves): Sublime's write fails AT THE PDF ITSELF,
    # under PdfPane's checked hold; the control's boxes (a held text
    # file's U, or a read-only one's W then U, P14); no C, D or A; the PDF
    # unchanged; the hold closed by the save's own on_post_save; the tab
    # stays, dirty, the mark pending. Revert: the T-child for every cause
    # (Z1: the write never at the PDF), or the own path with no hold (Z0:
    # page lines over the PDF, which the belt puts back).
    for cause in ("read-only", "held", "loading", "not open"):
        for route, act in SAVE_ROUTES_IX.items():
            reset()
            path, view, undo = refusal_case(
                "ix %s %s.pdf" % (cause, route.replace(">", "")), cause)
            before = read(path)
            del LOG[:], BOXES[:], PROMPTS[:]
            try:
                went = act(view)
                held = ours()
            finally:
                undo()
            tried, landed = writes_at(path)
            want = ([("W", os.path.basename(path))] if cause == "read-only"
                    else [])
            check("row 146: IX, %s, %s: refused at the PDF itself, the "
                  "control's boxes, the PDF unchanged, the hold closed"
                  % (cause, route),
                  not went and view.valid and tried and not landed
                  and BOXES == [path] and PROMPTS == want
                  and read(path) == before and not held
                  and view.file_name() == path and view.is_dirty()
                  and unwritten(view) == 1,
                  "went=%s writes=%d/%d boxes=%d %r holds=%s dirty=%s "
                  "pending=%d" % (went, landed, tried, len(BOXES), PROMPTS,
                                  held, view.is_dirty(), unwritten(view)))


@row(143)
def _():
    # F1 under IX: save_on_focus_lost, a read-only marked tab, closed by
    # ctrl+w, the tab's x, alt+f4 and Exit. The close's own promptless
    # save fails at the PDF itself, so Sublime asks S, as for a read-only
    # text file, and Escape ends the close: at most three quiet saves, no
    # D, A or C (P9's r.txt, P14). The tab stays, dirty, the mark pending,
    # the PDF unchanged. Revert: the T-child for every cause (Z1: "Save
    # Deleted File?", then a Save As dialog per queued save).
    closes = {
        "ctrl+w": lambda view: close(view, "abbrechen") == "closed",
        "the tab's x": lambda view: close(view, "abbrechen",
                                          command=None) == "closed",
        "alt+f4": lambda view: close_all(WIN, "close_window", "abbrechen"),
        "Exit": lambda view: close_all(WIN, "exit", "abbrechen"),
    }
    for route, act in closes.items():
        reset()
        path, view, undo = refusal_case("f1 %s.pdf" % route, "read-only")
        before = read(path)
        FOCUS_LOST[0] = True
        del LOG[:]
        try:
            went = act(view)
        finally:
            undo()
        tried, landed = writes_at(path)
        check("row 143: F1, a focus-lost close by %s of a read-only marked "
              "tab: S only, Escape ends it, at most three quiet saves" % route,
              not went and view.valid and PROMPTS == [("S", os.path.basename(
                  path))] and 1 <= tried <= 3 and not landed and not BOXES
              and read(path) == before and view.is_dirty()
              and unwritten(view) == 1,
              "went=%s %r saves=%d boxes=%d dirty=%s pending=%d" % (
                  went, PROMPTS, tried, len(BOXES), view.is_dirty(),
                  unwritten(view)))


@row(147)
def _():
    # The T-child where IX cannot hold (v3.12's U only, its put-back in
    # on_post_save): the PDF missing; a check that does not check (a
    # filesystem without share modes: the ineffective fake); another
    # program writing the PDF (the hold cannot be taken); not Windows. The
    # PDF unchanged (still absent, when it was), nothing written at it.
    # And a writable PDF with nothing in the way: IX (14.23.15.3 took the
    # size gate out; (C) took RESCUE_LIMIT itself out). Revert: the own path
    # without the check (Z2: the page lines over the PDF in the ineffective
    # fake).
    for case in ("missing", "a check that does not check",
                 "another program writes it", "not Windows",
                 "a writable PDF"):
        reset()
        path = copy_of("t-child %s.pdf" % case)
        view, viewer = open_tab(path)
        mark(viewer)
        before = read(path)
        if case == "missing":
            os.remove(path)
        elif case == "a check that does not check":
            WINAPI.effective = False
        elif case == "another program writes it":
            another_program(path, writes=True)
        elif case == "not Windows":
            WINDOWS[0] = False
        if case != "missing":
            # The flush fails for a cause the file does not show.
            BACKEND.write_fails = OSError(5, "the flush failed (the probe)")
        del LOG[:], BOXES[:], PROMPTS[:]
        try:
            went = menu_save(view)
            held = ours()
        finally:
            BACKEND.write_fails = None
            for handle in list(FOREIGN):
                WINAPI.CloseHandle(handle)
                FOREIGN.discard(handle)
        tried, landed = writes_at(path)
        ix = case == "a writable PDF"
        unchanged = (not os.path.exists(path) if case == "missing"
                     else read(path) == before)
        check("row 147: %s: %s, the PDF unchanged" % (
                  case, "IX, refused at the PDF itself" if ix else
                  "the T-child, U only, nothing written at the PDF"),
              not went and (bool(tried) == ix) and not landed
              and BOXES == [path] and not PROMPTS and unchanged and not held
              and view.file_name() == path and view.is_dirty()
              and unwritten(view) == 1,
              "writes=%d/%d boxes=%d %r unchanged=%s holds=%s" % (
                  landed, tried, len(BOXES), PROMPTS, unchanged, held))


@row(172)
def _():
    # (a) IX's precondition (14.23.16.2, 14.23.17.18 E; step 9a): a refusal
    # fails at the PDF itself only when every view of the buffer reads
    # atomic_save false -- his own setting, or a layer every view reads
    # (the project's, Y) -- and otherwise at the T-child: U only, no W,
    # nothing written at the PDF or beside it. A read-only marked tab, File
    # > Save; and the same through G4 (a raise after the divert). R5 (iii):
    # false on one view of two is not enough. The views are ones Y has not
    # reached (step 9b puts it on every view it meets). Revert: the
    # precondition removed (the model's write then takes the atomic path
    # under IX's hold: U, no W, its temp file left beside the PDF -- row 33).
    arms = (("his atomic_save false", False, (), True),
            ("his atomic_save true", True, (), False),
            ("his true, the tab's own view false, a clone without", True,
             ("tab",), False),
            ("his true, every view false", True, ("tab", "clone"), True))
    for raised in (False, True):
        for arm, his, set_on, ix in arms:
            reset()
            path = copy_of("precondition %s %s.pdf" % (raised, arm))
            before = read(path)
            view, viewer = open_tab(path)
            two = "clone" in arm or "clone" in set_on
            other = clone(view) if two else None
            mark(viewer)
            read_only(path)
            ATOMIC[0] = his
            for each in (view, other):
                if each is not None:        # views Y has not reached
                    each.settings().erase("atomic_save")
            for which in set_on:
                (view if which == "tab" else other).settings().set(
                    "atomic_save", False)
            fired = []
            real = L._divert

            def divert(*args, real=real, fired=fired):
                done = real(*args)
                if not fired:
                    fired.append(True)
                    raise RuntimeError("planted (the probe)")
                return done
            if raised:
                L._divert = divert
            del LOG[:], BOXES[:], PROMPTS[:]
            try:
                went = menu_save(view)
                held = ours()
            finally:
                if raised:
                    del L._divert
                writable(path)
            tried, landed = writes_at(path)
            want = [("W", os.path.basename(path))] if ix else []
            beside = [n for n in listing(path) if n.startswith(".subl")]
            check("row 172 (a): %s%s: %s" % (
                      arm, ", a raise after the divert (G4)" if raised else "",
                      "IX, W then U at the PDF itself" if ix else
                      "the T-child, U only, nothing at or beside the PDF"),
                  not went and bool(tried) == ix and not landed
                  and BOXES == [path] and PROMPTS == want and not beside
                  and read(path) == before and not held
                  and view.file_name() == path and view.is_dirty()
                  and unwritten(view) == 1 and bool(fired) == raised,
                  "went=%s writes=%d/%d boxes=%d %r beside=%s holds=%s "
                  "fired=%s" % (went, landed, tried, len(BOXES), PROMPTS,
                                beside, held, fired))
    # (b) A9 (R31 (d); step 9b): a view Y has not reached, his atomic_save
    # true, save_on_focus_lost, a focus-lost close of a read-only marked
    # tab: the T-child, then "has been deleted, save anyway?", then at most
    # one Save As dialog -- the T-child's refusal put Y on every view, so
    # every queued save after it is IX's, with no box -- and the close
    # stays, the PDF unchanged. Revert: the T-child not setting Y (a Save
    # As dialog per queued save, cut at the cap).
    reset()
    ATOMIC[0] = True
    path = copy_of("chain.pdf", SMALL)
    view, viewer = open_tab(path)
    view.settings().erase("atomic_save")    # a view the sweep did not reach
    mark(viewer)
    read_only(path)
    before = read(path)
    FOCUS_LOST[0] = True
    try:
        stayed = close(view, "abbrechen") == "stayed"
    finally:
        writable(path)
    dialogs = [b for b, _n in PROMPTS]
    cascade = bool(CASCADES)
    # F1: the buffer was never read (no birth read-back), so Sublime holds
    # no file state for it, and a failed save at a missing path asks S, not
    # D (promptless' table; measured for a never-read buffer: save-net
    # design 14.23.1, diag312 v311 "never read: S; escape; C once; 1 save",
    # its C under the setting true, so none here).
    check("row 172 (b): a view without Y, a focus-lost close: S (F1's "
          "never-read buffer, not D), then at most one Save As dialog, then "
          "IX; the close stays",
          stayed and "S" in dialogs and "D" not in dialogs
          and dialogs.count("A") <= 1
          and not cascade and read(path) == before and has_y(view),
          "stayed=%s %r cascade=%s y=%s" % (stayed, dialogs[:8], cascade,
                                             has_y(view)))


# ------------------------------------- names_the_pdf (step 8a; part D)

NAME_ROUTES = {"ctrl+s": ctrl_s, "File > Save": menu_save}


def saved_by_own_route(view, viewer, pdf, spellings, act):
    """A mark, then `act`: True when it went into `pdf` once by the own
    route -- Sublime's write at the decoy, none landing on any of
    `spellings` -- and nothing is left unwritten."""
    before = annots(pdf)
    mark(viewer)
    del LOG[:]
    act(view)
    landed = [e[1] for e in LOG if e[0] == "write" and e[2]
              and e[1] in spellings]
    return (annots(pdf) == before + 1 and is_pdf(pdf) and not landed
            and not unwritten(view)), "%d -> %d landed=%s pending=%d" % (
                before, annots(pdf), [os.path.basename(n) for n in landed],
                unwritten(view))


@row(174)
def _():
    # The own-name rule (14.23.17.18 D; round 3, N1-N3), here on posixpath
    # with model folders (IGNORES_CASE: other spellings that open the one
    # entry and are never listed); test_savenet runs it on ntpath and
    # posixpath alike, the drive letter included. (a) The exact spelling:
    # nothing listed. (b) A case spelling in a folder that ignores case:
    # the own route, by ctrl+s and File > Save. (c) A different existing
    # Thesis.pdf in a case-sensitive folder: a Save As; thesis.pdf
    # unchanged. (d) A case-only rename there: followed, on ctrl+s and File
    # > Save. (e) Both spellings missing: refused "missing", a Ja refused,
    # nothing made at either. (f) A folder that will not list: folded, the
    # own route, nothing adopted. (g) N1, a case-only rename in a folder
    # that ignores case (APFS, /mnt/c): the PDF. (h) N2: an 8.3 component,
    # final sigma and the dotless i. (i) N3: a confirmed spelling adopted
    # once; later calls list nothing.
    reset()
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    del LISTED[:]
    ok, detail = saved_by_own_route(view, viewer, path, (path,), ctrl_s)
    check("row 174 (a): the exact spelling: the own route, nothing listed",
          ok and not LISTED, "%s listed=%d" % (detail, len(LISTED)))
    for route, act in NAME_ROUTES.items():
        reset()
        path = copy_of("thesis.pdf")
        alias = spelling(path, "Thesis.pdf")
        ignoring_case(os.path.dirname(path))
        view, viewer = open_tab(path)
        view.buf.name = alias
        ok, detail = saved_by_own_route(view, viewer, path, (path, alias),
                                        act)
        check("row 174 (b): %s on a case spelling in a folder that ignores "
              "case: the own route" % route,
              ok and view.settings().get("pdf_pane_path") in (path, alias),
              detail)
    reset()
    path = copy_of("thesis.pdf")
    alias = spelling(path, "Thesis.pdf")
    ignoring_case(os.path.dirname(path))
    view, viewer = open_tab(path)
    view.buf.name = alias
    key(view)
    first = len(LISTED)
    key(view)
    key(view)
    check("row 174 (i): the confirmed spelling adopted at the first ask; "
          "later asks list nothing",
          first >= 1 and len(LISTED) == first
          and view.settings().get("pdf_pane_path") == alias
          and viewer.path == alias,
          "listed %d then %d, pdf_pane_path=%s" % (
              first, len(LISTED),
              os.path.basename(view.settings().get("pdf_pane_path"))))
    reset()
    path = copy_of("thesis.pdf")
    other = os.path.join(os.path.dirname(path), "Thesis.pdf")
    shutil.copy(FIXTURE, other)
    before, theirs = read(path), annots(other)
    view, viewer = open_tab(path)
    mark(viewer)
    view.buf.name = other               # Sublime renames before the pre
    menu_save(view)
    run_for(2500)
    check("row 174 (c): a different Thesis.pdf in a case-sensitive folder: a "
          "Save As, the copy there, thesis.pdf unchanged",
          annots(other) == theirs + 1 and is_pdf(other)
          and read(path) == before,
          "%d -> %d, thesis.pdf unchanged=%s" % (
              theirs, annots(other), read(path) == before))
    for route, act in NAME_ROUTES.items():
        reset()
        path = copy_of("thesis.pdf")
        view, viewer = open_tab(path)
        palette_rename(WIN, "Thesis.pdf")
        new = os.path.join(os.path.dirname(path), "Thesis.pdf")
        ok, detail = saved_by_own_route(view, viewer, new, (path, new), act)
        check("row 174 (d): %s after a case-only rename in a case-sensitive "
              "folder: followed, the mark in the renamed file" % route,
              ok and view.settings().get("pdf_pane_path") == new
              and "deleted or moved" not in line(view),
              "%s line=%r" % (detail, line(view)))
    for route, act in dict(NAME_ROUTES, **{"ctrl+w, Ja": lambda view: close(
            view, "ja")}).items():
        reset()
        path = copy_of("thesis.pdf")
        view, viewer = open_tab(path)
        mark(viewer)
        os.remove(path)
        alias = os.path.join(os.path.dirname(path), "Thesis.pdf")
        view.buf.name = alias
        act(view)
        run_for(2500)
        check("row 174 (e): %s, both spellings missing: refused \"deleted "
              "or moved\", nothing made at either" % route,
              view.valid and "deleted or moved" in line(view)
              and not os.path.lexists(alias) and not os.path.lexists(path)
              and unwritten(view) == 1,
              "valid=%s line=%r made=%s" % (view.valid, line(view),
                                            os.path.lexists(alias)))
    reset()
    path = copy_of("thesis.pdf")
    alias = spelling(path, "Thesis.pdf")
    folder_ = ignoring_case(os.path.dirname(path))
    view, viewer = open_tab(path)
    view.buf.name = alias
    os.chmod(folder_, 0o300)            # traverse and write, no listing
    try:
        ok, detail = saved_by_own_route(view, viewer, path, (path, alias),
                                        ctrl_s)
    finally:
        os.chmod(folder_, 0o755)
    check("row 174 (f): a folder that will not list: folded, the own route, "
          "nothing adopted",
          ok and view.settings().get("pdf_pane_path") == path, detail)
    for route, act in NAME_ROUTES.items():
        reset()
        old = copy_of("thesis.pdf")
        new = os.path.join(os.path.dirname(old), "Thesis.pdf")
        view, viewer = open_tab(old)
        os.rename(old, new)             # one entry, its case changed...
        os.symlink("Thesis.pdf", old)   # ...and the old case still opens it
        ignoring_case(os.path.dirname(new))
        view.retarget(new)
        sublime.drain()
        ok, detail = saved_by_own_route(view, viewer, new, (old, new), act)
        check("row 174 (g): POSIX, %s after a case-only rename in a folder "
              "that ignores case: the PDF, by the own route" % route,
              ok, detail)
    base = folder()
    real = os.path.join(base, "papers folder")
    os.mkdir(real)
    for short in ("PAPERS~1", "papers~1"):
        os.symlink("papers folder", os.path.join(base, short))
    ignoring_case(base)
    cases = (("an 8.3 component", os.path.join(base, "PAPERS~1",
                                                "thesis.pdf"),
              os.path.join(base, "papers~1", "thesis.pdf")),
             ("final sigma", "ΟΔΟΣ.pdf", "οδος.pdf"),
             ("the dotless i", "diploma.pdf", "d\u0131ploma.pdf"))
    for case, pdf, other in cases:
        reset()
        ignoring_case(base)
        if case == "an 8.3 component":
            if not os.path.exists(pdf):
                shutil.copy(FIXTURE, os.path.join(real, "thesis.pdf"))
        else:
            pdf = copy_of(pdf)
            other = spelling(pdf, other)
            ignoring_case(os.path.dirname(pdf))
        view, viewer = open_tab(pdf)
        view.buf.name = other
        ok, detail = saved_by_own_route(view, viewer, pdf, (pdf, other),
                                        ctrl_s)
        check("row 174 (h): N2, %s in a folder that ignores case: the PDF"
              % case, ok, detail)


# ------------------------------------------- one mutool run (step 12a)

@row(164)
def _():
    # B4 (14.23.15.3, C-21): one mutool run per flush -- a removal, a note
    # edit and an addition in one save are one run of the flush script --
    # and a raise inside it before its save leaves the PDF unchanged and
    # every mark pending (the save refused). Revert: three runs (Z19: the
    # removal's own save appends to the PDF, and the marks stay pending).
    for raising in (False, True):
        reset()
        path = copy_of("one run %s.pdf" % raising)
        view, viewer = open_tab(path)
        saved = [a for a in viewer.annots_by_page.get(15) or ()
                 if a.kind == "Text"] if wait_for(
            lambda: viewer.annots_state == "ready") else []
        viewer.remove_annotation(saved[0])
        viewer.note_annotation(saved[1], "edited in the same save")
        mark(viewer)
        if raising:
            viewer.add_pending(R.PageAnnotation(
                0, "NoSuchKind", [(10.0, 10.0, 20.0, 20.0)], ""))
        before = read(path)
        runs = []
        real = REAL._run_js

        def counted(script, *args, **kwargs):
            # The flush script with its spec in (review F2's literal).
            runs.append(script.startswith(
                R._FLUSH_JS.split("/*SPEC*/null")[0]))
            return real(script, *args, **kwargs)
        REAL._run_js = counted
        try:
            ctrl_s(view)
        finally:
            del REAL._run_js
        if raising:
            ok = (read(path) == before and unwritten(view) == 4
                  and view.is_dirty())
        else:
            ok = (read(path) != before and not unwritten(view)
                  and sum(runs) == 1)
        check("row 164: B4, a removal, an edit and an addition in one save%s:"
              " %s" % (", the run raising" if raising else "",
                       "the PDF unchanged, every mark pending" if raising
                       else "one run of the flush script"),
              ok and sum(runs) <= 1,
              "runs=%d unchanged=%s pending=%d" % (
                  sum(runs), read(path) == before, unwritten(view)))


# ------------------------------------- the Save As outcome (step 8b; part C)

SMALL_TARGETS = {
    "userunit.pdf": os.path.join(REPO, "tests", "fixtures", "print",
                                 "userunit.pdf"),
    "links.pdf": os.path.join(REPO, "tests", "fixtures", "print",
                              "links.pdf"),
    "annot-flags.pdf": os.path.join(REPO, "tests", "fixtures", "print",
                                    "annot-flags.pdf"),
}
SMALL_TEXTS = {
    "refs.bib": "@article{knuth84,\n  author = {Donald E. Knuth},\n  title "
                "= {Literate Programming},\n  journal = {The Computer "
                "Journal},\n  year = 1984,\n}\n" * 4,
    "note.txt": "Ask about section 3 before Friday: the bound in Lemma 2 "
                "needs the constant from the appendix.\n" * 6,
}
UNREADABLE = []             # row 192: the outcome's stat or read raised


def save_as(view, target, act=None):
    """A Save As by the API onto `target` (Sublime renames the view before
    its pre), File > Save's route; the editor's loop run past it. The
    PdfPane lines it left, from the status bar."""
    view.buf.name = target
    del STATUS[:]
    (act or menu_save)(view)
    run_for(2500)
    return list(STATUS)


def page_lines_of(viewer):
    return "\n" * (viewer.n_pages() - 1)


def lay_host(view, viewer, query):
    """The find panel's decoys for `query`, laid as findui lays them, on
    page 3: the host line Sublime would write if no save cleared it."""
    import PdfPane.core.decoys as D
    region = viewer.set_suffix(3, D.layout(query).text)
    if region is None or not viewer.owns_suffix(view):
        raise RuntimeError("no suffix region of the Viewer's own")
    return region


def save_as_oracle(row, target):
    """Row 176 (C3): every Save As line's claim matches the target's bytes,
    judged from the model's own record -- what its Sublime wrote there, what
    the target held before -- never by calling only_page_lines."""
    name = os.path.basename(target)
    now = read(target) if os.path.lexists(target) else None
    wrote, prior = WRITTEN.get(target), PRIOR.get(target)

    def sublimes(data):
        """Is `data` Sublime's write of the buffer, or a prefix of it?"""
        return wrote is not None and data is not None and wrote.startswith(
            data)
    claims, wrong = 0, []
    for message in STATUS:
        if name not in message:
            continue
        for words, holds in (
                ("this tab now shows the copy", now is not None
                 and now.startswith(b"%PDF") and not sublimes(now)
                 and now != prior),
                ("nothing was written there", now is None),
                ("left it as it is", now is not None and not sublimes(now)),
                ("holds what the Save As left there", now is not None
                 and not now.startswith(b"%PDF")
                 and (sublimes(now) or now == prior)),
                ("holds an incomplete file", now is not None
                 and not sublimes(now)),
                ("could not read", bool(UNREADABLE)),
                # Q-1 (batch 4): the target's own clause, from a read of it.
                ("%s holds a PDF that PdfPane did not write" % name,
                 now is not None and now.startswith(b"%PDF")
                 and not sublimes(now)),
                ("%s holds something else" % name, now is not None
                 and not now.startswith(b"%PDF") and not sublimes(now))):
            if words in message:
                claims += 1
                if not holds:
                    wrong.append(words)
    check("row 176 after row %s: every Save As line matches %s's bytes"
          % (row, name), not wrong,
          "claims=%d wrong=%r now=%r" % (claims, wrong,
                                         now[:24] if now else now))


def read_left(message):
    """A C-6 line saying what a target PdfPane left holds, from a read of
    it (batch 4 Q-1; it said "left it as it is" before)."""
    return any(words in message for words in (
        "holds a PDF that PdfPane did not write", "holds something else",
        "could not be read", " is empty", "still holds your PDF"))


def copy_over_fails(how):
    """The finished copy's byte copy over Sublime's write fails (C4; C-5's
    savenet.copy_over): at the open, part way, after its last byte, or --
    `how` a number -- after that many bytes. Only that copy."""
    mod = P.savenet
    real = mod.copy_over

    def copy_over(copy, target):
        if how == "at the open":
            raise OSError(28, "No space left on device (the probe)")
        data = read(copy)
        with open(target, "wb") as fh:
            fh.write(data if how == "after the last byte"
                     else data[:how] if isinstance(how, int)
                     else data[:len(data) // 2])
        raise OSError(28, "No space left on device (the probe)")
    mod.copy_over = copy_over
    return lambda: setattr(mod, "copy_over", real)


def held_by_another(path):
    """Another program holds `path` open, sharing reading only: Sublime's
    write of it fails there."""
    another_program(path)


def release_others():
    for handle in list(FOREIGN):
        WINAPI.CloseHandle(handle)
        FOREIGN.discard(handle)


@row(144)
def _():
    # A Save As whose final copy over Sublime's write fails (C4): a new
    # target is removed; an existing one is left as the line says. Revert:
    # no removal (Y6). Row 179 runs the whole ladder.
    for existed in (False, True):
        reset()
        path = copy_of("final copy fails %s.pdf" % existed)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(os.path.dirname(path), "the copy.pdf")
        if existed:
            with open(target, "w") as fh:
                fh.write("old notes\n")
        undo = copy_over_fails("at the open")
        try:
            said = save_as(view, target)
        finally:
            undo()
        there = os.path.lexists(target)
        check("row 144: the copy over fails, %s target: %s" % (
                  "an existing" if existed else "a new",
                  "left, the line says what it holds" if existed
                  else "removed, \"nothing was written there\""),
              (there if existed else not there)
              and view.file_name() == path and unwritten(view) == 1
              and any("could not write the annotations" not in m
                      and ("not a PDF" in m if existed else
                           "nothing was written there" in m) for m in said),
              "there=%s said=%r" % (there, said[-1:]))
        save_as_oracle(144, target)


@row(150)
def _():
    # 14.23.3 (a): a Save As of a restored tab still loading, its marks in
    # the mirror only: refused "loading", the marks kept, nothing at the
    # target. Revert: no _not_ready on the Save As path (Z5: the marks
    # erased) -- with C1's layout test (every Save As) also gone; either
    # alone refuses.
    reset()
    path = copy_of("loading save as.pdf")
    original, viewer = open_tab(path)
    mark(viewer)
    view = clone(original)
    BACKEND.gate.clear()
    close(original, "nein")
    sublime.drain()
    target = os.path.join(os.path.dirname(path), "too early.pdf")
    try:
        said = save_as(view, target)
    finally:
        BACKEND.gate.set()
    run_for(1500)
    check("row 150: a Save As while the heir still loads, its mark in the "
          "mirror: refused \"loading\", the mark kept, nothing at the target",
          not os.path.lexists(target) and unwritten(view) == 1
          and view.file_name() == path and len(BOXES) == 1,
          "there=%s pending=%d name=%s %r" % (
              os.path.lexists(target), unwritten(view),
              os.path.basename(view.file_name() or ""), said[-1:]))
    save_as_oracle(150, target)


@row(151)
def _():
    # 14.23.3 (b): exactly the marks write_copy wrote are booked. A mark
    # forced into the pending list between write_copy and the post (the
    # harness bypasses X) stays pending and is not booked. Revert: booking
    # the list as it is at on_post_save (Z6).
    reset()
    path = copy_of("exact booking.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    forced = R.PageAnnotation(1, "Highlight", [(72.0, 72.0, 200.0, 90.0)],
                              "", V.HIGHLIGHT_COLOUR)
    OTHER.plant["on_pre_save"] = lambda v: viewer.pending.append(
        V.PendingMark("add", forced))
    target = os.path.join(os.path.dirname(path), "booked.pdf")
    try:
        save_as(view, target)
    finally:
        OTHER.plant.clear()
    held = [m.annot for m in viewer.pending]
    check("row 151: a mark forced in after write_copy: still pending, not "
          "booked; the copy holds the one written",
          annots(target) == before + 1 and any(a is forced for a in held)
          and not any(a is forced for a in viewer.made),
          "%d -> %d pending=%d made=%d" % (before, annots(target),
                                           len(held), len(viewer.made)))
    save_as_oracle(151, target)


@row(153)
def _():
    # C2: a Save As whose own write fails, the target unchanged (another
    # program holds an existing PDF there): nothing over it, back on the
    # document, dirty, the line. The F9 arm: Sublime's in-place write fails
    # part way over an existing target, a prefix of the page lines left
    # there; the copy goes over it and the Save As succeeds; with the copy
    # failing too, "not a PDF: it holds what the Save As left there".
    # Reverts: copying over regardless (Z8); 14.23.17.17's UTF-8 content
    # test (the prefix read as "did not land", "nothing was written").
    reset()
    path = copy_of("own write fails.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(os.path.dirname(path), "someone else's.pdf")
    shutil.copy(SMALL, target)
    theirs = read(target)
    held_by_another(target)
    try:
        said = save_as(view, target)
    finally:
        release_others()
    check("row 153: the Save As's own write fails: the target untouched, back "
          "on the document, dirty, what it holds read from it (Q-1)",
          read(target) == theirs and view.file_name() == path
          and view.is_dirty() and unwritten(view) == 1
          and any(read_left(m) for m in said),
          "unchanged=%s name=%s %r" % (read(target) == theirs,
                                       os.path.basename(view.file_name()),
                                       said[-1:]))
    save_as_oracle(153, target)
    for copy_fails in (False, True):
        reset()
        path = copy_of("f9 %s.pdf" % copy_fails)
        view, viewer = open_tab(path)
        before = annots(path)
        mark(viewer)
        target = os.path.join(os.path.dirname(path), "old draft %s.txt"
                              % copy_fails)
        with open(target, "w") as fh:
            fh.write("an old draft he chose to replace\n" * 40)
        PARTIAL.add(target)
        undo = copy_over_fails("at the open") if copy_fails else (
            lambda: None)
        try:
            said = save_as(view, target)
        finally:
            undo()
        if copy_fails:
            ok = (view.file_name() == path and unwritten(view) == 1
                  and any("is not a PDF: it holds what the Save As left "
                          "there" in m for m in said))
        else:
            ok = (annots(target) == before + 1 and is_pdf(target)
                  and view.file_name() == target and not unwritten(view))
        check("row 153: F9, Sublime's in-place write fails part way: %s" % (
                  "the copy fails too: \"not a PDF: it holds what the Save "
                  "As left there\"" if copy_fails else
                  "the copy goes over the prefix, the Save As succeeds"),
              ok, "said=%r name=%s" % (said[-1:],
                                       os.path.basename(view.file_name())))
        save_as_oracle(153, target)


@row(173)
def _():
    # E9 (C2): a third party's change to the target while write_copy runs,
    # Sublime's own write then failing at that party's hold: PdfPane's copy
    # never goes over it. And round 3's real host: the find panel's decoys
    # laid ("Lemma", "Theorem 3.2") over 0.5-2 KB targets, a PDF and a text
    # file. Reverts: the identity taken before write_copy (copied over the
    # change); no clear at pre (the host in T: ink in the hundreds, the
    # small target copied over).
    cases = [("a document", "PdfPane's notes.pdf", None, None)]
    for query in ("Lemma", "Theorem 3.2"):
        for name, source in sorted(SMALL_TARGETS.items()):
            cases.append(("a small PDF", name, source, query))
        for name in sorted(SMALL_TEXTS):
            cases.append(("a small text", name, None, query))
    for kind, name, source, query in cases:
        reset()
        path = copy_of("third party %s %s.pdf" % (name, query))
        view, viewer = open_tab(path)
        mark(viewer)
        if query:
            lay_host(view, viewer, query)
        target = os.path.join(os.path.dirname(path), name)
        with open(target, "wb") as fh:
            fh.write(b"%PDF-1.4 placeholder\n" * 3)
        real = viewer.write_copy

        def their_change(into, sizes=None, real=real, target=target,
                         source=source, name=name):
            done = real(into, sizes)
            # Their program writes the target, and keeps it open for writing.
            if source:
                shutil.copyfile(source, target)
            elif name in SMALL_TEXTS:
                with open(target, "w") as fh:
                    fh.write(SMALL_TEXTS[name])
            else:
                shutil.copyfile(SMALL, target)
            held_by_another(target)
            return done
        viewer.write_copy = their_change
        try:
            said = save_as(view, target)
            theirs = read(target)
        finally:
            del viewer.write_copy
            release_others()
        check("row 173: a third party's change to %s (%s%s) during write_copy:"
              " left as it is, what it holds read from it (Q-1)" % (
                  name, kind, ", the host of %r laid" % query if query
                  else ""),
              view.file_name() == path and unwritten(view) == 1
              and not read(target).startswith(b"\n")
              and read(target) == theirs
              and any(read_left(m) for m in said),
              "%r" % said[-1:])
        save_as_oracle(173, target)


SHAPES = {
    "UTF-8": lambda t: t.encode("utf-8"),
    "UTF-8 with BOM": lambda t: b"\xef\xbb\xbf" + t.encode("utf-8"),
    "CRLF": lambda t: t.replace("\n", "\r\n").encode("utf-8"),
    "CR": lambda t: t.replace("\n", "\r").encode("utf-8"),
    "UTF-16 LE with BOM": lambda t: t.encode("utf-16"),
    "UTF-16 BE with BOM": lambda t: b"\xfe\xff" + t.encode("utf-16-be"),
    "Hexadecimal (no bytes)": lambda t: b"",
    "a final newline added": lambda t: (t + "\n").encode("utf-8"),
    "trimmed": lambda t: t.rstrip("\n").encode("utf-8"),
}


@row(175)
def _():
    # C2: the outcome is only_page_lines, over the target as the model's
    # Sublime wrote it in each shape (the host line cleared at pre, so T is
    # n - 1 newlines): copied over in every encoding, line ending, BOM,
    # Hexadecimal and trim; the no-host arms over five pages and over one
    # (an empty T: check-2 F2). Left untouched, each with its line: absent
    # (Sublime could not create it), an unchanged real PDF (held), page
    # lines with a third party's bytes after them (f4p-file). F4: the
    # buffer changed after the pre still copies over. (C) C-5's lower
    # bound: Hexadecimal's 0 B on a tab loaded as Hexadecimal, and a trim to
    # 0 B on one page, copied over; a trim to 0 B over several pages (a
    # writer's truncate looks the same) left as it is, "is empty", the copy
    # kept and named. Reverts: 14.23.17.17's UTF-8 decode; fe836d3's
    # identity test; the dirty verdict; ink without its +4; 0x00 out of the
    # byte set; the lower bound gone (several pages' 0 B copied over).
    five = os.path.join(REPO, "tests", "fixtures", "slides.pdf")
    one = os.path.join(ROOT, "one page.pdf")
    if not os.path.exists(one):
        R.subprocess.run(["mutool", "merge", "-o", one, FIXTURE, "1"],
                         capture_output=True, timeout=120)
    arms = [(shape, FIXTURE) for shape in SHAPES]
    arms += [("UTF-8 with BOM", five), ("UTF-16 LE with BOM", five),
             ("UTF-8 with BOM", one), ("UTF-8", one), ("trimmed", one)]
    for shape, source in arms:
        reset()
        path = copy_of("shape %s %d.pdf" % (shape, len(arms)), source)
        view, viewer = open_tab(path)
        before = annots(path)
        mark(viewer)
        target = os.path.join(os.path.dirname(path), "as %s.pdf" % shape)
        SHAPE[0] = SHAPES[shape]
        if shape.startswith("Hexadecimal"):
            view.buf.hexadecimal = True
        said = save_as(view, target)
        if shape == "trimmed" and viewer.n_pages() > 1:
            kept = [n for n in os.listdir(TEMP)
                    if n.startswith("pdfpane-saveas-")]
            check("row 175: (C) C-5, a trim to 0 B over %d pages: left as it "
                  "is, \"is empty\", the copy kept and named" % viewer.n_pages(),
                  read(target) == b"" and view.file_name() == path
                  and unwritten(view) == 1 and len(kept) == 1
                  and any("is empty" in m and kept[0] in m for m in said),
                  "size=%d kept=%r %r" % (len(read(target)), kept, said[-1:]))
            save_as_oracle(175, target)
            continue
        check("row 175: Sublime's write as %s over %d page(s): copied over" % (
                  shape, viewer.n_pages()),
              annots(target) == before + 1 and is_pdf_any(target)
              and view.file_name() == target and not unwritten(view),
              "%d -> %d %r" % (before, annots(target), said[-1:]))
        save_as_oracle(175, target)
    reset()
    path = copy_of("changed after the pre.pdf")
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    during(lambda: view.run_command("pdf_pane_splice", {"a": 0, "b": 0,
                                                        "text": " "}))
    target = os.path.join(os.path.dirname(path), "after the pre.pdf")
    said = save_as(view, target)
    check("row 175: F4, the buffer changed after the pre: copied over",
          annots(target) == before + 1 and view.file_name() == target,
          "%d -> %d %r" % (before, annots(target), said[-1:]))
    save_as_oracle(175, target)
    for case in ("absent", "an unchanged real PDF", "page lines and their "
                 "bytes"):
        reset()
        path = copy_of("untouched %s.pdf" % case)
        view, viewer = open_tab(path)
        mark(viewer)
        where = folder()
        target = os.path.join(where, "untouched.pdf")
        if case == "absent":
            os.chmod(where, 0o555)      # Sublime cannot create it there
        elif case == "an unchanged real PDF":
            shutil.copy(SMALL, target)
            held_by_another(target)
        else:
            AFTER_WRITE.append(lambda at, target=target: at == target and (
                open(at, "ab").write(b"their own bytes, appended")))
        try:
            said = save_as(view, target)
        finally:
            os.chmod(where, 0o755)
            release_others()
        word = ("did not create" if case == "absent"
                else "what it holds, read (Q-1)")
        check("row 175: %s: untouched, back on the document, \"%s\"" % (
                  case, word),
              view.file_name() == path and unwritten(view) == 1
              and any(("did not create" in m) if case == "absent"
                      else read_left(m) for m in said), "%r" % said[-1:])
        save_as_oracle(175, target)


def is_pdf_any(path):
    try:
        with open(path, "rb") as fh:
            return fh.read(5).startswith(b"%PDF")
    except OSError:
        return False


@row(177)
def _():
    # C2 bounded (c6): a 300 MB sparse target whose write failed: one stat,
    # nothing read; a target of exactly cap bytes: at most cap + 1 read.
    # Revert: reading the whole target.
    for size in ("300 MB", "cap"):
        reset()
        path = copy_of("bounded %s.pdf" % size)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(os.path.dirname(path), "big %s.bin" % size)
        cap = savenet.page_line_bounds(page_lines_of(viewer))[0]
        with open(target, "wb") as fh:
            if size == "300 MB":
                fh.truncate(300 * 1024 * 1024)
            else:
                fh.write(b"x" * cap)    # a document, cap bytes long
        held_by_another(target)
        stats, reads = [], []

        def counted_stat(name):
            stats.append(name)
            return os.stat(name)

        class Counted:
            def __init__(self, name, mode):
                self.fh = open(name, mode)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.fh.close()

            def read(self, n=-1):
                data = self.fh.read(n)
                reads.append(len(data))
                return data

        def counted(target, text, real=_only_page_lines, **kwargs):
            return real(target, text, stat=counted_stat, opener=Counted,
                        **kwargs)
        # holds_now's own reads of the target (its compare and its head),
        # counted too: savenet's `open` shadowed for this save, the
        # target's reads kept apart from those of the PdfPane's copy.
        held_reads = []

        def counted_open(name, mode="r", *args, **kwargs):
            fh = open(name, mode, *args, **kwargs)
            if os.path.abspath(name) != os.path.abspath(target):
                return fh
            real_read = fh.read

            def read(n=-1):
                data = real_read(n)
                held_reads.append(len(data))
                return data
            fh.read = read
            return fh
        savenet.only_page_lines = counted
        savenet.open = counted_open
        try:
            said = save_as(view, target)
        finally:
            savenet.only_page_lines = _only_page_lines
            del savenet.open
            release_others()
        # Per read: only_page_lines reads nothing past a stat of a target
        # bigger than its cap, at most cap + 1 bytes of one within it; a
        # read of holds_now's is at most the target's head (5 bytes) on
        # the 300 MB target -- bigger than the copy, so never compared --
        # and at most the target's own cap bytes within the cap. In total
        # (Q-1, batch 4: _what_it_holds reads the target once more by its
        # path): 5 bytes of the 300 MB target, and at most 3 * (cap + 1) +
        # 5 of the cap one -- never the whole of a big file.
        bound = 0 if size == "300 MB" else cap + 1
        held_bound = 5 if size == "300 MB" else cap
        total = sum(reads) + sum(held_reads)
        total_bound = 5 if size == "300 MB" else 3 * (cap + 1) + 5
        check("row 177: a %s target whose write failed: a stat, at most %d "
              "bytes per page-line read and %d per holds_now read, %d in "
              "all" % (size, bound, held_bound, total_bound),
              len(stats) >= 1 and all(r <= bound for r in reads)
              and held_reads and all(r <= held_bound for r in held_reads)
              and total <= total_bound
              and view.file_name() == path and unwritten(view) == 1,
              "stats=%d page-line reads=%r holds_now reads=%r %r" % (
                  len(stats), reads, held_reads, said[-1:]))
        os.remove(target)


@row(178)
def _():
    # C1: a Save As is refused while its buffer is not page lines -- a
    # read-back in flight, buffer_is_ours() False, and (check-2 F1) an
    # unmarked tab whose Viewer has no layout: the T-child, the model's
    # write abandoned (nothing at the target), the line, the marks kept.
    # Reverts: no refusal (the in-flight buffer's bytes at the target); the
    # layout test only with marks (the unmarked arm: T the PDF's bytes).
    for case in ("a read-back in flight", "not page lines",
                 "an unmarked tab with no layout"):
        reset()
        path = copy_of("not page lines %s.pdf" % case)
        if case == "an unmarked tab with no layout":
            original, viewer = open_tab(path)
            view = clone(original)
            BACKEND.gate.clear()
            close(original, "nein")
            sublime.drain()
        else:
            view, viewer = open_tab(path)
            mark(viewer)
            if case == "a read-back in flight":
                READ_MS[0] = 4000
                mark(viewer)
                menu_save(view)         # its read-back now in flight
                mark(viewer)
            else:
                view.buf.text = read(path).decode("latin-1")
        target = os.path.join(os.path.dirname(path), "too soon.pdf")
        try:
            del STATUS[:]
            view.buf.name = target
            menu_save(view)
            said = list(STATUS)
        finally:
            BACKEND.gate.set()
        here = os.path.lexists(target)
        run_for(5000)
        check("row 178: a Save As with %s: refused, nothing at the target, "
              "\"Save As again in a moment\"" % case,
              not here and view.file_name() == path
              and any("Save As again in a moment" in m for m in said),
              "there=%s name=%s %r" % (here, os.path.basename(
                  view.file_name() or ""), said[-1:]))
        save_as_oracle(178, target)


@row(179)
def _():
    # C4, F6's ladder when the copy over fails: a new target removed (at
    # the open, part way), "nothing was written there"; an existing one
    # holding Sublime's page lines (the copy fails at the open): "not a
    # PDF: it holds what the Save As left there"; part way: "an incomplete
    # file"; after its last byte: equal to the copy, a success (C-46).
    # Revert: the labelling by a PDF header test (savenet.is_pdf_file,
    # removed since as dead code).
    arms = (("a new", "at the open", "nothing was written there"),
            ("a new", "part way", "nothing was written there"),
            ("an existing", "at the open", "holds what the Save As left "
             "there"),
            ("an existing", "part way", "holds an incomplete file"),
            ("an existing", "after the last byte", None))
    for which, how, words in arms:
        reset()
        path = copy_of("ladder %s %s.pdf" % (which, how))
        view, viewer = open_tab(path)
        before = annots(path)
        mark(viewer)
        target = os.path.join(os.path.dirname(path), "ladder.pdf")
        if which == "an existing":
            with open(target, "w") as fh:
                fh.write("his notes, replaced on purpose\n")
        undo = copy_over_fails(how)
        try:
            said = save_as(view, target)
        finally:
            undo()
        if words is None:
            ok = (annots(target) == before + 1 and view.file_name() == target
                  and not unwritten(view))
        else:
            ok = (view.file_name() == path and unwritten(view) == 1
                  and any(words in m for m in said)
                  and os.path.lexists(target) == (which == "an existing"))
        check("row 179: the copy over fails %s, %s target: %s" % (
                  how, which, words or "equal to the copy: a success"),
              ok, "%r" % said[-1:])
        save_as_oracle(179, target)


class Watcher:
    """The find wiring of a tab whose panel is up with a query, as far as
    the host line goes (findui's _Tab): rewritten lays the decoys again."""

    def __init__(self, view, viewer, query):
        self.view, self.viewer, self.query = view, viewer, query
        self.up = True
        self.calls = 0

    def active(self):
        return self.up

    def rewritten(self):
        self.calls += 1
        self.lay()

    def lay(self):
        import PdfPane.core.findui as F
        F._ensure_suffix(WIN, self.view, self.viewer, self.query)
        # _tab hands it findui's own, on the view's place (W1)
        self.viewer.place(self.view).suffix_watcher = self

    def __getattr__(self, name):
        return lambda *a, **k: None


@row(191)
def _():
    # C1 (round 3): every save's keyed pre clears the find panel's host
    # line first -- a plain save, a refusal, a Save As -- so the decoy, the
    # refusal's write and the Save As target get n - 1 page lines; a find
    # keystroke in the gap lays nothing; at X's end the relay lays the
    # decoys again with the panel up, and not with it closed. On a
    # Hexadecimal-loaded tab with a host that is not hex, no box (R37).
    # Reverts: the clear on Save As only (the plain save's decoy carries
    # the host; the hex box); no relay; laying allowed in the gap.
    import PdfPane.core.findui as F
    for kind in ("a plain save", "a refusal", "a Save As",
                 "a plain save, the panel closed", "a plain save, a hex tab"):
        reset()
        path = copy_of("host %s.pdf" % kind.replace(",", ""))
        view, viewer = open_tab(path)
        mark(viewer)
        watcher = Watcher(view, viewer, "Lemma")
        F._TABS.pop(view.id(), None)
        watcher.lay()
        laid = viewer.owns_suffix(view)
        if "closed" in kind:
            watcher.up = False
        if "hex" in kind:
            view.buf.hexadecimal = True
        if kind == "a refusal":
            flush_fails(path)
        gap = []

        def keystroke():
            watcher.lay()
            gap.append(viewer.host_text)
        during(keystroke)
        try:
            if kind == "a Save As":
                target = os.path.join(os.path.dirname(path), "host copy.pdf")
                view.buf.name = target
            menu_save(view)
        finally:
            BACKEND.write_fails = None
        written = [text for _at, text in TEXTS]
        run_for(4000)
        sublime.drain()
        relaid = viewer.owns_suffix(view)
        boxes = [p for p in PROMPTS if p[0] == "X"]
        want = page_lines_of(viewer)
        check("row 191: %s with the find's decoys laid: Sublime writes %d "
              "page lines and no host, nothing laid in the gap, %s" % (
                  kind, viewer.n_pages() - 1,
                  "laid again by the relay" if watcher.up else
                  "left to the next act"),
              laid and written and all(t == want for t in written)
              and gap == [None] and relaid == watcher.up
              and (watcher.calls >= 1) == watcher.up and not boxes,
              "laid=%s writes=%r gap=%r relaid=%s relays=%d boxes=%r" % (
                  laid, [len(t) for t in written], gap, relaid,
                  watcher.calls, boxes))
    # R41: the clear's splice is on Sublime's undo stack. No undo route
    # brings the host line back past the buffer's repair, or a dirty dot
    # onto a tab whose marks are written: ctrl+z is PdfPane's own while the
    # tab names its PDF; in a save's gap it is Sublime's (A1), and Edit >
    # Undo may be (unmeasured) -- both meet a read-only buffer. With the
    # UNREAL option that Sublime's undo ignores read-only, the stack's
    # entries come back and the repair puts page lines over them.
    for ignores in (False, True):
        for route in ("ctrl+z in the gap", "Edit > Undo after the save"):
            reset()
            UNDO_IGNORES_READ_ONLY[0] = ignores
            path = copy_of("undo %s %s.pdf" % (ignores, route.replace(
                ">", "")))
            view, viewer = open_tab(path)
            mark(viewer)
            watcher = Watcher(view, viewer, "Lemma")
            F._TABS.pop(view.id(), None)
            watcher.lay()
            watcher.up = False          # the panel closed: nothing relays

            undone = []

            def native_undo(view=view, hooked=True):
                before = view.buf.text
                if not hooked or L.on_text_command(view, "undo", {}) is None:
                    view.run_command("undo")
                undone.append(view.buf.text != before)
            if route == "ctrl+z in the gap":
                during(native_undo)
            menu_save(view)
            run_for(2500)
            if route != "ctrl+z in the gap":
                native_undo(hooked=False)       # the menu: no command hook
            for _ in range(3):
                run_for(500)
                viewer.poll()
                sublime.drain()
            check("row 191: R41, %s%s: no host line, page lines, no dirty "
                  "dot on the saved tab" % (
                      route, " [UNREAL option: undo ignores read-only]"
                      if ignores else ""),
                  viewer.buffer_is_ours() and viewer.host_text is None
                  and view.buf.text == page_lines_of(viewer)
                  and not view.is_dirty() and not unwritten(view)
                  and undone == [ignores],
                  "undone=%r ours=%s host=%r text=%d dirty=%s" % (
                      undone, viewer.buffer_is_ours(), viewer.host_text,
                      len(view.buf.text), view.is_dirty()))


@row(192)
def _():
    # C2 (round 3, landed finding 2): the outcome's stat raises
    # PermissionError (R34: an existing file's \\wsl.localhost\...\mnt\c
    # spelling), and in a second arm its read raises: the target untouched,
    # back on the document, the "could not read X ... may hold" line, no
    # raise out of on_post_save. Reverts: the error mapped to False ("left
    # it as it is" over the model's page lines: row 176); the error raised
    # (the tab left named after the target).
    for where in ("the stat", "the read"):
        reset()
        path = copy_of("unreadable %s.pdf" % where)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(os.path.dirname(path), "over wsl.pdf")

        def denied(*args, **kwargs):
            UNREADABLE.append(where)
            raise PermissionError(13, "Permission denied", target)

        def unreadable(target, text, real=_only_page_lines, **kwargs):
            return real(target, text,
                        stat=denied if where == "the stat" else os.stat,
                        opener=denied if where == "the read" else open,
                        **kwargs)
        del UNREADABLE[:]
        savenet.only_page_lines = unreadable
        try:
            said = save_as(view, target)
        finally:
            savenet.only_page_lines = _only_page_lines
        check("row 192: %s raises: the target untouched, back on the "
              "document, \"could not read\"" % where,
              read(target) == WRITTEN.get(target) and view.file_name() == path
              and unwritten(view) == 1 and not RAISED
              and any("could not read over wsl.pdf" in m for m in said),
              "name=%s raised=%r %r" % (os.path.basename(view.file_name()),
                                        RAISED, said[-1:]))
        save_as_oracle(192, target)
        del UNREADABLE[:]
    # R42 (measured on the rig): an existing file's \\wsl.localhost\...\mnt\c
    # spelling -- os.path.exists answers False, stat and open raise 13, and
    # Sublime's write never lands (U). Nothing raises, the target is never
    # taken for one the Save As made (no removal), and the line is C2's
    # "could not read".
    reset()
    path = copy_of("over wsl mnt c.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(os.path.dirname(path), "his existing.pdf")
    shutil.copy(SMALL, target)
    theirs = read(target)
    held_by_another(target)
    real_exists = os.path.exists

    def denied(*args, **kwargs):
        UNREADABLE.append("R42")
        raise PermissionError(13, "Permission denied", target)
    os.path.exists = lambda name: False if name == target else real_exists(
        name)
    savenet.only_page_lines = lambda target_, text, real=_only_page_lines, \
        **kwargs: real(target_, text, stat=denied, opener=denied, **kwargs)
    try:
        said = save_as(view, target)
    finally:
        os.path.exists = real_exists
        savenet.only_page_lines = _only_page_lines
        release_others()
    check("row 192: R42, exists False, stat and open raising 13, the write "
          "failed: nothing raised, the target his, \"could not read\"",
          read(target) == theirs and view.file_name() == path
          and unwritten(view) == 1 and not RAISED
          and any("could not read his existing.pdf" in m for m in said),
          "name=%s raised=%r %r" % (os.path.basename(view.file_name()),
                                    RAISED, said[-1:]))
    save_as_oracle(192, target)
    del UNREADABLE[:]


# --------------------------------------- the mark's identity (step 12b; A)

def read_again(viewer, path):
    """The file read again -- a poll reload's, PdfPane: Reload's, a
    recompile's -- its annotations delivered to the Viewer (M3)."""
    viewer._deliver_annots(REAL.annotations(path), None)


def annots_ready(viewer):
    if not wait_for(lambda: viewer.annots_state == "ready"):
        raise RuntimeError(viewer.annots_state)


def saved_notes(path, texts, page=0, author="", colour=(1.0, 1.0, 0.0)):
    """Notes another program put in the file, one per text, down page 1."""
    REAL.write_annotations(path, [R.PageAnnotation(
        page, "Text", [(100.0, 100.0 + 20 * i, 118.0, 118.0 + 20 * i)], text,
        colour) for i, text in enumerate(texts)], author=author)


def record_of(viewer, contents, page=0):
    found = [a for a in viewer.annots_by_page.get(page, ())
             if a.contents == contents]
    if len(found) != 1:
        raise RuntimeError((contents, [a.contents for a in
                                       viewer.annots_by_page.get(page, ())]))
    return found[0]


def notes_in(path):
    return sorted(a.contents for a in REAL.annotations(path)
                  if a.kind == "Text" and a.page == 0)


def ops(viewer):
    return [(m.op, m.annot.obj, m.text, m.stale) for m in viewer.pending]


MOVE_INTO = R._OPEN_JS + r"""
/* Another program reuses an object number: object B's dictionary moves
 * into object A, and B's own entry leaves the page (what a renumbering
 * leaves: A's number names B's record now). */
var a = doc.newIndirect(%(a)d, 0), b = doc.newIndirect(%(b)d, 0);
var keys = [];
b.forEach(function (v, k) { keys.push([k, v]); });
var old = [];
a.forEach(function (v, k) { old.push(k); });
for (var i = 0; i < old.length; i++) a.delete(old[i]);
for (var i = 0; i < keys.length; i++) a.put(keys[i][0], keys[i][1]);
var annots = doc.findPage(%(page)d).get("Annots");
for (var i = annots.length - 1; i >= 0; i--) {
	var e = annots.get(i);
	if (e.isIndirect() && e.asIndirect() === %(b)d) annots.delete(i);
}
saveIncremental();
print("MOVED");
"""


def move_into(path, a, b, page=0):
    """Object `a`'s number names object `b`'s record from now on."""
    rc, out, err = REAL._run_js(MOVE_INTO % {"a": a, "b": b, "page": page},
                                path)
    if "MOVED" not in out:
        raise RuntimeError((rc, out, err))
    stamp = os.path.getmtime(path)
    return stamp


DUPLICATE = R._OPEN_JS + r"""
var p0 = doc.findPage(0), p1 = doc.findPage(%(to)d);
var a0 = p0.get("Annots"), ref = null;
for (var i = 0; i < a0.length; i++)          /* not its Popup's entry */
	if (a0.get(i).isIndirect() && a0.get(i).asIndirect() === %(obj)d)
		ref = a0.get(i);
var a1 = p1.get("Annots");
if (!a1 || !a1.isArray()) {
	a1 = doc.newArray();
	a1.push(ref);
	p1.put("Annots", a1);          /* a new array is put once filled */
} else {
	a1.push(ref);
}
saveIncremental();
print("DUPLICATED");
"""

BUILD = R._OPEN_JS + r"""
var p0 = doc.findPage(0);
var arr = p0.get("Annots");
if (!arr || !arr.isArray()) { arr = doc.newArray(); p0.put("Annots", arr); }
function arrOf(v) { var a = doc.newArray(); for (var k = 0; k < v.length; k++) a.push(v[k]); return a; }
function form(bbox, ops) {
	var d = doc.newDictionary(); d.put("Type", doc.newName("XObject"));
	d.put("Subtype", doc.newName("Form")); d.put("BBox", arrOf(bbox));
	return doc.addStream(ops, d);
}
var what = scriptArgs[2];
if (what === "ap") {
	/* o3: a note with its own 24 x 24 /AP, a Square with /BS /W 4. */
	var n = doc.newDictionary();
	n.put("Type", doc.newName("Annot")); n.put("Subtype", doc.newName("Text"));
	n.put("Rect", arrOf([100, 600, 124, 624])); n.put("Contents", doc.newString("o3 note"));
	n.put("C", arrOf([1, 1, 0]));
	var ap = doc.newDictionary(); ap.put("N", form([0, 0, 24, 24], "1 1 0 rg 0 0 24 24 re f")); n.put("AP", ap);
	arr.push(doc.addObject(n));
	var q = doc.newDictionary();
	q.put("Type", doc.newName("Annot")); q.put("Subtype", doc.newName("Square"));
	q.put("Rect", arrOf([100, 281.9, 200, 341.9])); q.put("Contents", doc.newString("o3 square"));
	q.put("C", arrOf([1, 0, 0]));
	var bs = doc.newDictionary(); bs.put("W", 4); q.put("BS", bs);
	var ap2 = doc.newDictionary(); ap2.put("N", form([0, 0, 100, 60], "1 0 0 RG 4 w 2 2 96 56 re S")); q.put("AP", ap2);
	arr.push(doc.addObject(q));
} else {
	/* M2: two direct dictionaries on one page. */
	var d1 = doc.newDictionary();
	d1.put("Type", doc.newName("Annot")); d1.put("Subtype", doc.newName("Text"));
	d1.put("Rect", arrOf([200, 600, 218, 618])); d1.put("Contents", doc.newString("direct note"));
	arr.push(d1);
	var d2 = doc.newDictionary();
	d2.put("Type", doc.newName("Annot")); d2.put("Subtype", doc.newName("Square"));
	d2.put("Rect", arrOf([200, 300, 260, 340])); d2.put("Contents", doc.newString("direct square"));
	arr.push(d2);
}
saveIncremental();
print("BUILT");
"""


def build(path, what):
    rc, out, err = REAL._run_js(BUILD, path, [what])
    if "BUILT" not in out:
        raise RuntimeError((rc, out, err))


def console(fn):
    """What fn printed to the console (still printed)."""
    return capture(fn)


@row(181)
def _():
    # M1, M7, M10: twins never share an identity, so each lookup hits its
    # own mark -- row 127's duplicate (two identical highlights), one word
    # highlighted twice by two reviewers, and a removal followed by a
    # re-highlight of the same word. And an edit then a removal of one
    # saved note in one flush: removed, no orphan line (M7). Reverts: the
    # geometry key (twins swap); the edit not dropped (a false orphan).
    rect = (72.0, 300.0, 200.0, 318.0)
    for case in ("row 127's duplicate", "two reviewers"):
        reset()
        path = copy_of("twins %s.pdf" % case.replace("'", ""), SMALL)
        REAL.write_annotations(path, [R.PageAnnotation(
            0, "Highlight", [rect], "", (1.0, 1.0, 0.0))], author="him")
        REAL.write_annotations(path, [R.PageAnnotation(
            0, "Highlight", [rect], "", (1.0, 1.0, 0.0) if
            case == "row 127's duplicate" else (0.0, 1.0, 0.0))],
            author="him" if case == "row 127's duplicate" else "her")
        view, viewer = open_tab(path)
        annots_ready(viewer)
        first, second = [a for a in viewer.annots_by_page[0]
                         if a.kind == "Highlight"]
        viewer.remove_annotation(second)
        hits = (viewer.marked_for_removal(second),
                viewer.marked_for_removal(first))
        ctrl_s(view)
        left = [a for a in REAL.annotations(path) if a.kind == "Highlight"]
        check("row 181: %s: a removal of the second hits it alone" % case,
              hits == (True, False) and len(left) == 1
              and left[0].obj == first.obj,
              "hits=%r left=%r" % (hits, [a.obj for a in left]))
    reset()
    path = copy_of("twins rehighlight.pdf", SMALL)
    REAL.write_annotations(path, [R.PageAnnotation(
        0, "Highlight", [rect], "", (1.0, 1.0, 0.0))])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    old = [a for a in viewer.annots_by_page[0] if a.kind == "Highlight"][0]
    viewer.remove_annotation(old)
    new = R.PageAnnotation(0, "Highlight", [rect], "", V.HIGHLIGHT_COLOUR)
    viewer.add_pending(new)
    looks = (viewer.marked_for_removal(old), viewer.is_pending(new),
             viewer.is_pending(old), viewer.marked_for_removal(new))
    ctrl_s(view)
    left = [a for a in REAL.annotations(path) if a.kind == "Highlight"]
    check("row 181: a removal and a re-highlight of the same word: each "
          "lookup its own; one highlight left, the new",
          looks == (True, True, False, False) and len(left) == 1
          and left[0].obj != old.obj,
          "looks=%r left=%r" % (looks, [a.obj for a in left]))
    reset()
    path = copy_of("edit then remove.pdf", SMALL)
    saved_notes(path, ["edited, then removed"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    note = record_of(viewer, "edited, then removed")
    viewer.note_annotation(note, "an edit first")
    viewer.remove_annotation(note)
    said = console(lambda: ctrl_s(view))
    check("row 181: an edit then a removal of one note in one flush: "
          "removed, no orphan line",
          "edited, then removed" not in notes_in(path)
          and "an edit first" not in notes_in(path)
          and "not written" not in said and not viewer.pending,
          "notes=%r said=%r" % (notes_in(path), said[-200:]))


@row(182)
def _():
    # M3, M6 (amended, K4): a renumbering re-read -- `mutool clean -gggg` of
    # the file -- with a pending edit and a pending removal whose numbers
    # name other notes now: both hidden at the re-read, with the line;
    # neither shown on the note that took its number; the flush orphans
    # both, a console line each with the typed text, and the tab is clean.
    # Reverts: validation only in the script (the edit's text shows on the
    # note that took its number); orphaning at the re-read (row 196).
    reset()
    path = copy_of("renumbered.pdf", SMALL)
    saved_notes(path, ["note %d" % i for i in range(12)])
    cleaned = os.path.join(os.path.dirname(path), "cleaned.pdf")
    R.subprocess.run(["mutool", "clean", "-gggg", path, cleaned],
                     capture_output=True, timeout=120)
    before = {a.obj: a.contents for a in REAL.annotations(path)}
    after = {a.obj: a.contents for a in REAL.annotations(cleaned)}
    moved = [o for o in sorted(before) if o in after
             and after[o] != before[o]]
    view, viewer = open_tab(path)
    annots_ready(viewer)
    edited, removed = (record_of(viewer, before[moved[0]]),
                       record_of(viewer, before[moved[1]]))
    viewer.note_annotation(edited, "his edit, typed")
    viewer.remove_annotation(removed)
    shutil.copyfile(cleaned, path)
    viewer.stat()                       # the document's own reload aside
    del STATUS[:]
    read_again(viewer, path)
    hidden = [m.stale for m in viewer.pending]
    took = [a for a in viewer.annots_by_page[0]
            if a.obj in (edited.obj, removed.obj)]
    shown = [(viewer.text_of(a), viewer.marked_for_removal(a)) for a in took]
    check("row 182: a renumbering re-read: the edit and the removal hidden, "
          "neither on the note that took its number, the line",
          hidden == [True, True] and len(took) == 2
          and all(text == a.contents and not struck
                  for a, (text, struck) in zip(took, shown))
          and "do not fit" in view.get_status("pdfpane_sync"),
          "hidden=%r shown=%r" % (hidden, shown))
    said = console(lambda: ctrl_s(view))
    check("row 182: the flush orphans both: a console line each, the typed "
          "text kept, the tab clean",
          said.count("not written (changed by another program)") == 2
          and '"his edit, typed"' in said and not viewer.pending
          and not view.is_dirty() and not unwritten(view),
          "said=%r pending=%r" % (said[-300:], ops(viewer)))


@row(183)
def _():
    # M5 (amended, K4): a removal queued, then another program edits the
    # note keeping its number: at the re-read the removal is hidden and the
    # note shows the new text unstruck; the flush orphans it and deletes
    # nothing. Revert: a removal without a base.
    reset()
    path = copy_of("their edit.pdf", SMALL)
    saved_notes(path, ["as he read it"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.remove_annotation(record_of(viewer, "as he read it"))
    REAL.update_annotations(path, [([a for a in REAL.annotations(path)
                                     if a.contents == "as he read it"][0],
                                    "their edit")])
    viewer.stat()
    read_again(viewer, path)
    now = record_of(viewer, "their edit")
    check("row 183: another program's edit, the number kept: the removal "
          "hidden, the note shown with their text, unstruck",
          [m.stale for m in viewer.pending] == [True]
          and not viewer.marked_for_removal(now)
          and viewer.text_of(now) == "their edit", repr(ops(viewer)))
    said = console(lambda: ctrl_s(view))
    check("row 183: the flush orphans it, and deletes nothing",
          "their edit" in notes_in(path) and "not written" in said
          and not viewer.pending, "notes=%r" % notes_in(path))


@row(184)
def _():
    # M4: the flush books what the file now says. A note with its own /AP
    # (24 x 24, read back 18 x 18 after PdfPane's edit) and a Square with
    # /BS /W 4: an edit of each, then in the read-back gap -- before the
    # annotations are read again -- a second edit of the note and a removal
    # of the Square: no false orphan. On /UserUnit, a note added, saved,
    # undone with ctrl+z and saved: removed. Reverts: booking the written
    # rect (the /UserUnit note stays); booking the pre-op read (the /AP arm:
    # a false orphan).
    reset()
    path = copy_of("own ap.pdf")
    build(path, "ap")
    view, viewer = open_tab(path)
    annots_ready(viewer)
    note, square = record_of(viewer, "o3 note"), record_of(viewer, "o3 square")
    viewer.note_annotation(note, "first edit")
    viewer.note_annotation(square, "square edited")
    gate = threading.Event()
    real = REAL.annotations
    REAL.annotations = lambda *a, **k: gate.wait(30) and None or real(
        *a, **k)
    try:
        ctrl_s(view)
        run_for(1500)
        note = [a for a in viewer.annots_by_page[0] if a.obj == note.obj][0]
        square = [a for a in viewer.annots_by_page[0]
                  if a.obj == square.obj][0]
        viewer.note_annotation(note, "second edit")
        viewer.remove_annotation(square)
    finally:
        gate.set()
        del REAL.annotations
    said = console(lambda: ctrl_s(view))
    check("row 184: on a note with its own /AP, a second edit and a removal "
          "in the read-back gap: no false orphan",
          "not written" not in said and "second edit" in notes_in(path)
          and "o3 square" not in [a.contents for a in
                                  REAL.annotations(path)],
          "said=%r notes=%r" % (said[-200:], notes_in(path)))
    reset()
    path = copy_of("user unit.pdf", SMALL_TARGETS["userunit.pdf"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    before = annots(path)
    viewer.note_at(0, 20.0, 20.0, "on /UserUnit")
    ctrl_s(view)
    run_for(1500)
    written = annots(path)
    P.PdfPaneUndoMarkCommand(view).run(None)
    said = console(lambda: ctrl_s(view))
    check("row 184: /UserUnit, a note added, saved, then ctrl+z and saved: "
          "removed (its booked rect is its read-back)",
          written == before + 1 and annots(path) == before
          and "not written" not in said,
          "%d -> %d -> %d said=%r" % (before, written, annots(path),
                                      said[-200:]))


@row(186)
def _():
    # M2: direct-dictionary annotations (obj 0) are shown and never
    # changed: both of two on one page read and shown (their tooltips),
    # neither offered for Remove or Edit, never in a spec. Reverts: offering
    # them (an op queued, then "not written"); deduplicating obj 0 (one
    # lost).
    reset()
    path = copy_of("direct.pdf")
    build(path, "direct")
    view, viewer = open_tab(path)
    annots_ready(viewer)
    # A note's hover comes with its page's sheet (C6): wait for page 1's
    # raster before reading the titles.
    if not wait_for(lambda: 0 in viewer.cache):
        raise RuntimeError("page 1 was never drawn")
    direct = [a for a in viewer.annots_by_page.get(0, ()) if not a.obj]
    w, h = viewer.layout.page_size(0)
    titles = " ".join(t or "" for t in viewer.page_bands(0, w, h)[2])
    offered = [viewer.changeable(a) for a in direct]
    did = [viewer.remove_annotation(a) for a in direct] + [
        viewer.note_annotation(a, "his edit") for a in direct]
    check("row 186: two direct dictionaries on one page: both shown, "
          "neither offered, nothing queued",
          len(direct) == 2 and "direct note" in titles
          and "direct square" in titles and offered == [False, False]
          and not viewer.pending,
          "direct=%d offered=%r did=%r pending=%r" % (
              len(direct), offered, did, ops(viewer)))


@row(187, ORDERS)
def _(route, order):
    # M1: a pending addition A keeps its serial across a plugin reload
    # (rebuild_views) and a hot-exit restore (the mirror); a new mark B gets
    # another, and B's note does not change A. Revert: a counter from 1
    # per plugin host.
    reset()
    reloaded(187, route, order)   # A: the first mark of a generation (F4)
    path = copy_of("serial.pdf", SMALL)
    view, viewer = open_tab(path)
    viewer.note_at(0, 300.0, 400.0, "A")
    serial = viewer.pending[0].annot.serial
    reloaded(187, route, order)
    wait_for(lambda: loaded(view))
    viewer = V.for_view(view)
    after_reload = [m.annot.serial for m in viewer.pending]
    items = view.settings().get("pdf_pane_pending")
    WIN.views_.remove(view)             # the session ends with the tab
    view.valid = False
    restored_view = sublime_restored(path, marks=0, dirty=True)
    restored_view.settings().set("pdf_pane_pending", items)
    restart()
    wait_for(lambda: loaded(restored_view))
    viewer = V.for_view(restored_view)
    after_restore = [m.annot.serial for m in viewer.pending]
    # New marks, each edited: a counter that starts again in the new host
    # gives the first of them A's serial (review F4: the control tab's mark
    # had made A the second, and one B missed it; A is now the first of its
    # host, and ten Bs leave room).
    for i in range(10):
        viewer.note_at(0, 300.0, 420.0 + 20 * i, "B%d" % i)
        viewer.note_annotation(viewer.pending[-1].annot, "B%d, edited" % i)
    serials = [m.annot.serial for m in viewer.pending]
    texts = [m.annot.contents for m in viewer.pending]
    check("row 187: A's serial through a reload and a restore; ten new marks "
          "each another; their notes leave A",
          after_reload == [serial] and after_restore == [serial]
          and len(set(serials)) == 11
          and texts == ["A"] + ["B%d, edited" % i for i in range(10)],
          "%r %r %r %r" % (after_reload, after_restore, serials, texts))


@row(188)
def _():
    # M6: an orphan leaves the pending list. A later save shows no orphan
    # line again, and a redo cannot bring it back. Revert: orphans kept
    # pending (the line on every save).
    reset()
    path = copy_of("orphan once.pdf", SMALL)
    saved_notes(path, ["as read"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.note_annotation(record_of(viewer, "as read"), "his edit")
    REAL.update_annotations(path, [([a for a in REAL.annotations(path)
                                     if a.contents == "as read"][0],
                                    "theirs")])
    # The declined-reload rule: a save never writes into a file the tab
    # did not read (design 2); the tab reads it again first -- his Reload,
    # the marked tab declined until then -- and the edit no longer fits.
    viewer.last_stat = 0.0
    viewer.poll()
    sublime.drain()
    if viewer.disk[0] == "changed":
        viewer.reload()
    wait_for(lambda: viewer.disk[0] == "claimed"
             and viewer.claim == V.file_state(path))
    annots_ready(viewer)
    first = console(lambda: ctrl_s(view))
    mark(viewer)
    second = console(lambda: ctrl_s(view))
    redo = viewer.redo_mark()
    check("row 188: orphaned once: not pending, no line at the next save, "
          "no redo",
          "not written" in first and "not written" not in second
          and redo is None and not viewer.pending,
          "first=%r second=%r redo=%r" % (first[-120:], second[-120:], redo))


@row(190, ORDERS)
def _(route, order):
    # M11: an old-format mirror (HEAD's items: no obj, no serial, no base)
    # with an addition, an edit and a removal, loaded after a plugin
    # reload: the addition pending with a uuid; the edit and the removal
    # orphaned, a console line each with the typed text; the mark as the
    # file has it. Reverts: an old "note" treated as an addition (a second
    # note written); an old item matched by its contents and first rect (a
    # third key).
    reset()
    path = copy_of("old mirror.pdf", SMALL)
    saved_notes(path, ["in the file"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    rec = record_of(viewer, "in the file")
    old = [{"op": "add", "text": None, "page": 0, "kind": "Text",
            "rects": [[300.0, 400.0, 318.0, 418.0]], "contents": "old add",
            "colour": [1.0, 1.0, 0.0]},
           {"op": "note", "text": "old edit, typed", "page": 0,
            "kind": "Text", "rects": [list(r) for r in rec.rects],
            "contents": "in the file", "colour": [1.0, 1.0, 0.0]},
           {"op": "remove", "text": None, "page": 0, "kind": "Text",
            "rects": [list(r) for r in rec.rects],
            "contents": "in the file", "colour": [1.0, 1.0, 0.0]}]
    view.settings().set("pdf_pane_pending", old)
    said = console(lambda: (reloaded(190, route, order),
                            wait_for(lambda: loaded(view))))
    viewer = V.for_view(view)
    annots_ready(viewer)
    kept = [(m.op, m.annot.contents, bool(m.annot.serial))
            for m in viewer.pending]
    ctrl_s(view)
    check("row 190: an old mirror: the addition kept with a uuid, the edit "
          "and the removal orphaned with their text, the mark as the file "
          "has it",
          kept == [("add", "old add", True)]
          and said.count("not written (made by an older PdfPane") == 2
          and '"old edit, typed"' in said
          and notes_in(path) == sorted(["in the file", "old add"]),
          "kept=%r notes=%r said=%r" % (kept, notes_in(path), said[-300:]))


@row(194)
def _():
    # M3, K2 (the probe half): his yellow highlight's removal queued; then
    # the number of it holds a colleague's green twin (another program,
    # MOVE_INTO). At the re-read the removal is hidden; the flush orphans
    # it; the colleague's highlight is still there after the save. Revert:
    # validation without colour, author and date (her mark deleted).
    reset()
    path = copy_of("twin of hers.pdf", SMALL)
    rect = (72.0, 300.0, 200.0, 318.0)
    REAL.write_annotations(path, [R.PageAnnotation(
        0, "Highlight", [rect], "", (1.0, 1.0, 0.0))], author="him")
    REAL.write_annotations(path, [R.PageAnnotation(
        0, "Highlight", [rect], "", (0.0, 1.0, 0.0))], author="a colleague")
    view, viewer = open_tab(path)
    annots_ready(viewer)
    his, hers = [a for a in viewer.annots_by_page[0]
                 if a.kind == "Highlight"]
    viewer.remove_annotation(his)
    move_into(path, his.obj, hers.obj)
    viewer.stat()
    read_again(viewer, path)
    hidden = [m.stale for m in viewer.pending]
    said = console(lambda: ctrl_s(view))
    left = [a.author for a in REAL.annotations(path)]
    check("row 194: his number holding her green twin: the removal hidden, "
          "orphaned at the flush, her highlight kept",
          hidden == [True] and left == ["a colleague"]
          and "not written" in said, "hidden=%r left=%r" % (hidden, left))


@row(195)
def _():
    # M3, K3: pending additions on page 3 and on page 1; the file shrinks to
    # one page. At the re-read the page-3 addition is hidden; the flush
    # orphans it and writes the page-1 one. Revert: no page check in the
    # script ("Page not found", nothing written, the save refused).
    reset()
    path = copy_of("shrinks.pdf", SMALL)
    view, viewer = open_tab(path)
    viewer.note_at(2, 100.0, 100.0, "on page 3")
    viewer.note_at(0, 100.0, 100.0, "on page 1")
    one = os.path.join(os.path.dirname(path), "one page.pdf")
    R.subprocess.run(["mutool", "merge", "-o", one, SMALL, "1"],
                     capture_output=True, timeout=120)
    replace_pdf(path, one)
    reloaded = reload_now([viewer], 1)
    annots_ready(viewer)
    hidden = [(m.annot.contents, m.stale) for m in viewer.pending]
    said = console(lambda: ctrl_s(view))
    check("row 195: the file shrunk to one page: the page-3 note hidden, "
          "then orphaned; the page-1 note written",
          reloaded and hidden == [("on page 3", True), ("on page 1", False)]
          and notes_in(path) == ["on page 1"] and "its page is gone" in said
          and not viewer.pending,
          "hidden=%r notes=%r said=%r" % (hidden, notes_in(path),
                                          said[-200:]))


@row(196)
def _():
    # M3, K4: a re-read taken while another program writes the file in
    # place (a partial prefix, MEASURED to read without raising, the mark
    # missing), then the whole file: the ops on that mark hidden, then
    # shown again, and the flush writes them. Revert: orphaning at the
    # re-read (the ops lost).
    reset()
    path = copy_of("partial read.pdf", SMALL)
    saved_notes(path, ["to edit", "to remove"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    edited, removed = record_of(viewer, "to edit"), record_of(viewer,
                                                               "to remove")
    viewer.note_annotation(edited, "edited")
    viewer.remove_annotation(removed)
    whole = REAL.annotations(path)
    viewer._deliver_annots([a for a in whole if a.obj not in (
        edited.obj, removed.obj)], None)
    hidden = [m.stale for m in viewer.pending]
    viewer._deliver_annots(REAL.annotations(path), None)
    shown = [m.stale for m in viewer.pending]
    ctrl_s(view)
    check("row 196: a partial read hides the ops, the whole one shows them "
          "again, the flush writes them",
          hidden == [True, True] and shown == [False, False]
          and notes_in(path) == ["edited"],
          "hidden=%r shown=%r notes=%r" % (hidden, shown, notes_in(path)))
    # And a read asked for before a flush asked for its own -- the open's,
    # slow -- is dropped when it lands late: it describes the file before
    # the flush, and would hide what the flush booked (ctrl+z refused).
    reset()
    path = copy_of("late read.pdf", SMALL)
    gates = [threading.Event(), threading.Event()]
    real = REAL.annotations
    asked = []

    def slow(*args, **kwargs):
        n = len(asked)
        asked.append(n)
        out = real(*args, **kwargs)         # the file as it is now
        gates[min(n, 1)].wait(30)
        return out
    REAL.annotations = slow
    try:
        view, viewer = open_tab(path)
        if not wait_for(lambda: asked):
            raise RuntimeError("never asked")
        mark(viewer)
        ctrl_s(view)
        run_for(1500)
        gates[0].set()                  # the open's read lands, late
        wait_for(lambda: len(asked) > 1)
        run_for(500)
        sublime.drain()
        undo = viewer.undo_mark()       # before the flush's own read lands
    finally:
        for gate in gates:
            gate.set()
        del REAL.annotations
    check("row 196: the open's read, landing after a flush's: dropped; the "
          "written mark is not hidden, and ctrl+z reaches it",
          undo is not V.STALE and undo is not None and undo.op == "remove",
          "undo=%r unfit=%r" % (undo, viewer.unfit))


@row(197)
def _():
    # M5, M10, K5: the base is the read record's contents, never text_of.
    # (a) a second edit before saving -- "old" in the file, "mid" pending,
    # "new" typed: written, no refusal; (b) an edit then a removal: removed,
    # no orphan; (c) a save with annotation_edit "keep" and an author while
    # the panel is open on the edited note: the commit after it writes, no
    # "changed by another program". Reverts: the base from text_of ((a)
    # refused, (b) orphaned); no rebase at the flush ((c) refused).
    reset()
    path = copy_of("second edit.pdf", SMALL)
    saved_notes(path, ["old"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.note_annotation(record_of(viewer, "old"), "mid")
    open_note(view, viewer, record_of(viewer, "old"))
    del STATUS[:]
    PANELS.answer("new")
    sublime.drain()
    refused = any("changed by another program" in m for m in STATUS)
    ctrl_s(view)
    check("row 197 (a): a second edit before saving: written, no refusal",
          not refused and notes_in(path) == ["new"],
          "refused=%s notes=%r" % (refused, notes_in(path)))
    reset()
    path = copy_of("edit and remove.pdf", SMALL)
    saved_notes(path, ["old"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.note_annotation(record_of(viewer, "old"), "mid")
    viewer.remove_annotation(record_of(viewer, "old"))
    said = console(lambda: ctrl_s(view))
    check("row 197 (b): an edit then a removal: removed, no orphan",
          notes_in(path) == [] and "not written" not in said,
          "notes=%r said=%r" % (notes_in(path), said[-200:]))
    reset()
    settings = V.settings()
    kept = settings.get("annotation_author"), settings.get("annotation_edit")
    settings.set("annotation_author", "R. Marginal")
    settings.set("annotation_edit", "keep")
    try:
        path = copy_of("rebased.pdf", SMALL)
        saved_notes(path, ["old"])
        view, viewer = open_tab(path)
        annots_ready(viewer)
        viewer.note_annotation(record_of(viewer, "old"), "mid")
        open_note(view, viewer, record_of(viewer, "old"))
        ctrl_s(view)
        run_for(1500)
        del STATUS[:]
        PANELS.answer("new")
        sublime.drain()
        refused = any("changed by another program" in m for m in STATUS)
        ctrl_s(view)
    finally:
        settings.set("annotation_author", kept[0] or "")
        settings.set("annotation_edit", kept[1] or "keep")
    check("row 197 (c): a save with \"keep\" while the panel is open: the "
          "commit after it writes, no \"changed by another program\"",
          not refused and len(notes_in(path)) == 1
          and notes_in(path)[0].startswith("new"),
          "refused=%s notes=%r" % (refused, notes_in(path)))
    # (d) The same with "claim", whose write moves the note's author and
    # date: the record the panel opened on is rebased with its contents,
    # so the commit is not "gone" (review F1's rule). Revert: the flush
    # rebases the contents only ((d) reads "gone").
    reset()
    settings.set("annotation_author", "R. Marginal")
    settings.set("annotation_edit", "claim")
    try:
        path = copy_of("rebased claim.pdf", SMALL)
        saved_notes(path, ["old"], author="a colleague")
        view, viewer = open_tab(path)
        annots_ready(viewer)
        viewer.note_annotation(record_of(viewer, "old"), "mid")
        open_note(view, viewer, record_of(viewer, "old"))
        ctrl_s(view)
        run_for(1500)
        authors = [a.author for a in REAL.annotations(path)
                   if a.kind == "Text"]
        del STATUS[:]
        PANELS.answer("new")
        sublime.drain()
        status = list(STATUS)
        ctrl_s(view)
    finally:
        settings.set("annotation_author", kept[0] or "")
        settings.set("annotation_edit", kept[1] or "keep")
    check("row 197 (d): a save with \"claim\" (author and date moved) while "
          "the panel is open: the commit after it writes, not \"gone\"",
          authors == ["R. Marginal"] and notes_in(path) == ["new"]
          and not any("gone" in m or "another program" in m
                      for m in status),
          "authors=%r status=%r notes=%r" % (authors, status, notes_in(path)))


@row(198)
def _():
    # M3, K6: `undone`, `made` and `booked` are validated at every read. A
    # removal undone into `undone`, then the number names another mark:
    # ctrl+y refused with the line, no other mark struck. The same for a
    # stale `made` entry and ctrl+z, and for a stale `booked` entry at a
    # note's commit ("gone", the text in the console). Revert: undone, made
    # and booked not validated.
    rect = (72.0, 300.0, 200.0, 318.0)
    reset()
    path = copy_of("stale undone.pdf", SMALL)
    REAL.write_annotations(path, [R.PageAnnotation(
        0, "Highlight", [rect], "", (1.0, 1.0, 0.0))])
    saved_notes(path, ["took the number"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    high = [a for a in viewer.annots_by_page[0] if a.kind == "Highlight"][0]
    other = record_of(viewer, "took the number")
    viewer.remove_annotation(high)
    viewer.undo_mark()
    move_into(path, high.obj, other.obj)
    viewer.stat()
    read_again(viewer, path)
    redo = viewer.redo_mark()
    struck = [viewer.marked_for_removal(a) for a in viewer.annots_by_page[0]]
    check("row 198: a stale undone removal: ctrl+y refused, nothing struck",
          redo is V.STALE and not any(struck) and not viewer.pending,
          "redo=%r struck=%r" % (redo, struck))
    reset()
    path = copy_of("stale made.pdf", SMALL)
    saved_notes(path, ["took the number"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    other = record_of(viewer, "took the number")
    mark(viewer)
    ctrl_s(view)
    run_for(1500)
    made = viewer.made[-1]
    move_into(path, made.obj, other.obj)
    viewer.stat()
    read_again(viewer, path)
    undo = viewer.undo_mark()
    check("row 198: a stale made entry: ctrl+z refused, nothing queued",
          undo is V.STALE and not viewer.pending,
          "undo=%r pending=%r" % (undo, ops(viewer)))
    reset()
    path = copy_of("stale booked.pdf", SMALL)
    saved_notes(path, ["took the number"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    other = record_of(viewer, "took the number")
    viewer.note_at(0, 300.0, 400.0, "pending, then written")
    open_note(view, viewer, viewer.pending[-1].annot)
    ctrl_s(view)
    run_for(1500)
    booked = list(viewer.booked.values())[0]
    move_into(path, booked.obj, other.obj)
    viewer.stat()
    read_again(viewer, path)
    del STATUS[:]
    said = console(lambda: (PANELS.answer("typed on it"), sublime.drain()))
    check("row 198: a stale booked entry at the commit: \"gone\", the text "
          "in the console, nothing queued",
          any("that note is gone" in m for m in STATUS)
          and '"typed on it"' in said and not viewer.pending
          and PANELS.up is None,
          "status=%r pending=%r" % (STATUS[-1:], ops(viewer)))


@row(199)
def _():
    # M8, K7: one object on two pages; an edit through page 1 and then
    # through page 2 before one flush: one edit, written, no orphan; both
    # pages show it. Revert: edits keyed by (page, obj) (the second
    # orphaned as "changed by another program").
    reset()
    path = copy_of("two pages.pdf", SMALL)
    saved_notes(path, ["on two pages"])
    obj = [a for a in REAL.annotations(path)
           if a.contents == "on two pages"][0].obj
    rc, out, err = REAL._run_js(DUPLICATE % {"to": 1, "obj": obj}, path)
    if "DUPLICATED" not in out:
        raise RuntimeError((out, err))
    view, viewer = open_tab(path)
    annots_ready(viewer)
    one, two = record_of(viewer, "on two pages"), record_of(
        viewer, "on two pages", page=1)
    viewer.note_annotation(one, "through page 1")
    viewer.note_annotation(two, "through page 2")
    count = len(viewer.pending)
    said = console(lambda: ctrl_s(view))
    shown = sorted(viewer.text_of(a) for p in (0, 1)
                   for a in viewer.annots_by_page.get(p, ())
                   if a.obj == one.obj)
    check("row 199: one object on two pages, edited through each: one edit, "
          "written, no orphan, both pages show it",
          count == 1 and "not written" not in said
          and shown == ["through page 2", "through page 2"],
          "ops=%d shown=%r said=%r" % (count, shown, said[-200:]))


@row(200)
def _():
    # M7, K8: the note panel open on N, N removed through the context menu,
    # then Enter: "gone", the typed text in the console, nothing queued.
    # Revert: a mark marked for removal accepted by the commit (its text
    # dropped silently at the flush).
    reset()
    path = copy_of("removed while typing.pdf", SMALL)
    saved_notes(path, ["N"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    open_note(view, viewer, record_of(viewer, "N"))
    viewer.remove_annotation(record_of(viewer, "N"))
    del STATUS[:]
    said = console(lambda: (PANELS.answer("typed into N"), sublime.drain()))
    check("row 200: a note removed while its panel is open: \"gone\", the "
          "typed text in the console, nothing queued but the removal",
          any("that note is gone" in m for m in STATUS)
          and '"typed into N"' in said and PANELS.up is None
          and [m.op for m in viewer.pending] == ["remove"],
          "status=%r ops=%r" % (STATUS[-1:], ops(viewer)))


@row(201)
def _():
    # Part B, C8's no-tab case (the coordinator's call 2026-10-24): the
    # panel open, its tab and every clone closed, then Enter: no reopen; the
    # typed text in the console; the line "thesis.pdf is no longer open --
    # your note text is in the console"; nothing written. Revert: a reopen
    # with no Viewer (a panel whose commit can never land).
    reset()
    path = copy_of("note gone.pdf", SMALL)
    view, viewer = open_tab(path)
    before = read(path)
    open_note(view, viewer)
    close(view, "nein")
    sublime.drain()
    del STATUS[:]
    said = console(lambda: (PANELS.answer("nowhere to go"), sublime.drain()))
    check("row 201: the tab and every clone closed: no reopen, the text in "
          "the console, the line, nothing written",
          PANELS.up is None and '"nowhere to go"' in said
          and any("note gone.pdf is no longer open -- your note text is in "
                  "the console" in m for m in STATUS)
          and read(path) == before and not V.VIEWERS,
          "up=%s status=%r" % (PANELS.up is not None, STATUS[-1:]))


# ----------------------------------- the note's commit (step 10; part B)

def saved_note(viewer):
    """verify.pdf's "A short note." (page 15), as the Viewer read it."""
    if not wait_for(lambda: viewer.annots_state == "ready"):
        raise RuntimeError(viewer.annots_state)
    return [a for a in viewer.annots_by_page.get(15) or ()
            if a.kind == "Text" and a.contents == "A short note."][0]


def reopened(typed):
    """The panel is up again with what he typed, the caret at its end."""
    widget = PANELS.widgets[-1] if PANELS.widgets else None
    return (PANELS.up is not None and widget is not None
            and widget.text == typed and widget.caret_at_end())


def loading_heir(name):
    """A tab and its clone; the note's panel opened on the tab, then the
    tab closed with the clone's load held: the heir has the keys and a
    Viewer with no layout. (path, the tab, the heir)."""
    path = copy_of(name)
    view, viewer = open_tab(path)
    heir = clone(view)
    open_note(view, viewer)
    BACKEND.gate.clear()
    close(view, "nein")
    sublime.drain()
    return path, view, heir


@row(166)
def _():
    # C8 (14.23.15.3): the note's commit finds its Viewer when Enter is
    # pressed. The tab closed while the panel was up, with a clone open:
    # the note lands in the heir's pending list, and ctrl+s there writes
    # it. (With no clone left: row 201.) Revert: the captured Viewer (Z21:
    # the note goes into the closed tab's Viewer).
    reset()
    path = copy_of("note heir.pdf")
    view, viewer = open_tab(path)
    heir = clone(view)
    open_note(view, viewer)
    close(view, "nein")
    sublime.drain()
    laid = wait_for(lambda: V.for_view(heir) is not None
                    and V.for_view(heir).layout is not None)
    run_for(1500)
    PANELS.answer("on the heir")
    sublime.drain()
    pending = [(m.op, m.annot.contents) for m in V.for_view(heir).pending] \
        if laid else None
    before = annots(path)
    ctrl_s(heir)
    check("row 166: C8, a note committed after the tab closed with a clone "
          "open: in the heir's pending list, and written from there",
          laid and not view.valid and pending == [("add", "on the heir")]
          and annots(path) == before + 1 and not unwritten(heir),
          "laid=%s pending=%r %d -> %d" % (laid, pending, before,
                                           annots(path)))


@row(170)
def _():
    # (a) E10: the note's commit is refused while its Viewer has no layout
    # -- the heir of a closed tab before its load lands: the line says so,
    # nothing is added, and the panel comes back with the typed text; once
    # laid out, Enter adds it. ((b), the annotation re-resolved by
    # identity, is step 12b's.) Revert: no layout check in the commit.
    reset()
    path, view, heir = loading_heir("note not laid out.pdf")
    now = V.for_view(heir)
    del STATUS[:]
    PANELS.answer("while it loads")
    sublime.drain()
    refused = (now is not None and now.layout is None
               and not now.pending and not unwritten(heir)
               and any("has not finished loading" in m for m in STATUS)
               and reopened("while it loads"))
    BACKEND.gate.set()
    laid = wait_for(lambda: now.layout is not None)
    run_for(1500)
    PANELS.answer(PANELS.widgets[-1].text)
    sublime.drain()
    check("row 170 (a): the commit while its Viewer has no layout: refused, "
          "the panel back with the typed text; laid out, Enter adds it",
          refused and laid and [(m.op, m.annot.contents) for m in now.pending]
          == [("add", "while it loads")],
          "refused=%s laid=%s pending=%r status=%r" % (
              refused, laid, [(m.op, m.annot.contents) for m in now.pending],
              STATUS[-3:]))
    # (b) M10 (step 12b): the commit re-resolves the mark by its identity
    # -- across a flush (a pending note's serial, through `booked`), across
    # a Save As's adoption, and in an heir -- and the edit lands on it.
    # Revert: `is` (each reads "gone").
    for case in ("across a flush", "across a Save As", "in an heir"):
        reset()
        path = copy_of("by identity %s.pdf" % case, SMALL)
        if case != "across a flush":
            saved_notes(path, ["in the file"])
        view, viewer = open_tab(path)
        annots_ready(viewer)
        if case == "across a flush":
            viewer.note_at(0, 300.0, 400.0, "pending")
            target = viewer.pending[-1].annot
        else:
            target = record_of(viewer, "in the file")
        open_note(view, viewer, target)
        heir = view
        if case == "across a flush":
            ctrl_s(view)
        elif case == "across a Save As":
            save_as(view, os.path.join(os.path.dirname(path), "adopted.pdf"))
        else:
            heir = clone(view)
            close(view, "nein")
            sublime.drain()
            wait_for(lambda: loaded(heir))
        run_for(1500)
        now = V.for_view(heir)
        annots_ready(now)
        del STATUS[:]
        PANELS.answer("edited %s" % case)
        sublime.drain()
        got = [(m.op, m.text) for m in now.pending]
        check("row 170 (b): the commit re-resolves its mark by identity %s"
              % case,
              got == [("note", "edited %s" % case)]
              and not any("gone" in m for m in STATUS),
              "pending=%r status=%r" % (got, STATUS[-1:]))


@row(180)
def _():
    # Part B (his decision, 2026-10-24): a refused commit reopens the panel
    # with the text he TYPED, not the file's, with the caret at its end --
    # a new note and an edit of a saved one ("A short note."), refused
    # while held (Enter in a save's gap) and while not laid out (an heir
    # loading). The changed-base and gone-mark arms need the mark identity
    # (step 12b). Revert: reopen with text_of.
    for cause in ("held", "not laid out"):
        for which in ("a new note", "an edit of a saved note"):
            reset()
            typed = "what he typed, %s" % cause
            if cause == "held":
                path = copy_of("typed held %s.pdf" % which)
                view, viewer = open_tab(path)
                mark(viewer)
                annot = saved_note(viewer) if "edit" in which else None
                open_note(view, viewer, annot, 15 if annot else 0)
                during(lambda: PANELS.answer(typed))
                menu_save(view)
                run_for(2500)
            else:
                path = copy_of("typed loading %s.pdf" % which)
                view, viewer = open_tab(path)
                heir = clone(view)
                annot = saved_note(viewer) if "edit" in which else None
                open_note(view, viewer, annot, 15 if annot else 0)
                BACKEND.gate.clear()
                close(view, "nein")
                sublime.drain()
                PANELS.answer(typed)
                sublime.drain()
                BACKEND.gate.set()
            why = "being saved" if cause == "held" else "not finished loading"
            check("row 180: %s refused %s: the panel back with the typed "
                  "text, the caret at its end" % (which, cause),
                  reopened(typed) and any(why in m for m in STATUS),
                  "up=%s text=%r sel=%r" % (
                      PANELS.up is not None, PANELS.widgets[-1].text,
                      [(r.a, r.b) for r in PANELS.widgets[-1].selection]))
            PANELS.cancel()
    # The changed-base and gone arms (step 12b). Another program edits the
    # note while the panel is open: the panel back with HIS text, theirs in
    # the console, and a second Enter writes his over theirs, knowingly. A
    # note gone meanwhile (taken back with ctrl+z): no reopen, his text in
    # the console.
    reset()
    path = copy_of("typed changed base.pdf", SMALL)
    saved_notes(path, ["as he opened it"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    open_note(view, viewer, record_of(viewer, "as he opened it"))
    REAL.update_annotations(path, [([a for a in REAL.annotations(path)
                                     if a.contents == "as he opened it"][0],
                                    "theirs, meanwhile")])
    viewer.stat()
    read_again(viewer, path)
    del STATUS[:]
    said = console(lambda: (PANELS.answer("his text"), sublime.drain()))
    back = reopened("his text") and any(
        "changed by another program while you typed" in m for m in STATUS)
    PANELS.answer(PANELS.widgets[-1].text)
    sublime.drain()
    ctrl_s(view)
    check("row 180: a changed base: the panel back with his text, theirs in "
          "the console, and the second Enter writes his",
          back and '"theirs, meanwhile"' in said
          and notes_in(path) == ["his text"],
          "back=%s notes=%r" % (back, notes_in(path)))
    reset()
    path = copy_of("typed gone.pdf", SMALL)
    view, viewer = open_tab(path)
    viewer.note_at(0, 300.0, 400.0, "taken back")
    open_note(view, viewer, viewer.pending[-1].annot)
    P.PdfPaneUndoMarkCommand(view).run(None)
    del STATUS[:]
    said = console(lambda: (PANELS.answer("typed on it"), sublime.drain()))
    check("row 180: a gone mark: no reopen, the typed text in the console",
          PANELS.up is None and '"typed on it"' in said
          and any("that note is gone" in m for m in STATUS)
          and not viewer.pending,
          "up=%s status=%r" % (PANELS.up is not None, STATUS[-1:]))


OVERWRITE_ROUTES = {
    "File > Save": menu_save,
    "ctrl+w, Ja": lambda view: close(view, "ja") == "closed",
    "Save All": lambda view: close_all(WIN, "save_all"),
}


def overwrite_case(name, atomic_on, answer="overwrite", reader=False,
                   reached=True):
    """A read-only marked tab, his atomic_save `atomic_on`, Y on its view
    unless `reached` is False (a view Y has not reached), W answered
    `answer`: (path, the tab, what each pre saw -- PdfPane's holds open, the
    attribute writable --, what each post left -- the holds, the line).
    The listener after PdfPane's records them. `reader`: another program
    reads the PDF meanwhile, sharing reading only (a viewer's lock: IX can
    still hold it)."""
    path = copy_of(name)
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    if reader:
        another_program(path)
    ATOMIC[0] = atomic_on
    if not reached:
        view.settings().erase("atomic_save")
    W_ANSWER[0] = answer
    at_pre, at_post = [], []
    OTHER.plant["on_pre_save"] = lambda v: at_pre.append(
        (len(ours()), os.access(path, os.W_OK)))
    OTHER.plant["on_post_save"] = lambda v: at_post.append(
        (len(ours()), line(v)))
    del LOG[:], BOXES[:], PROMPTS[:]
    return path, view, at_pre, at_post


def end_overwrite_case():
    OTHER.plant.clear()
    for handle in list(FOREIGN):
        WINAPI.CloseHandle(handle)
        FOREIGN.discard(handle)


@row(167)
def _():
    # A7 (14.23.17.1; R29, R1 (d)): each hold ends at its own save's
    # on_post_save, and W comes after it. Overwrite starts a new save whose
    # pre still finds the PDF read-only (R29: Sublime clears the attribute
    # after the pres): refused again under IX, with a hold of its own, so
    # its write fails at the hold and nothing reaches the PDF; the
    # attribute is clear afterwards, the tab dirty, the mark pending. With
    # his atomic_save true the same, since Y is on the view (step 9b); on a
    # view Y has not reached, the T-child (step 9a), U "path not found", no
    # W, no retry. Revert: the retry's pre takes no hold (its write, after
    # the attribute is cleared, puts page lines over the PDF).
    for his, reached in ((False, True), (True, True), (True, False)):
        atomic_on = his and not reached
        for route, act in OVERWRITE_ROUTES.items():
            reset()
            path, view, at_pre, at_post = overwrite_case(
                "overwrite %s %s %s.pdf" % (his, reached,
                                            route.replace(">", "")),
                his, reached=reached)
            before = read(path)
            try:
                went = act(view)
            finally:
                end_overwrite_case()
            tried, landed = writes_at(path)
            posted = [n for n, _line in at_post]
            if not atomic_on:
                shape = (at_pre == [(1, False), (1, False)]
                         and posted == [0, 0] and tried == 2
                         and PROMPTS == [("W", os.path.basename(path))]
                         and os.access(path, os.W_OK))
            else:
                shape = (at_pre == [(0, False)] and posted == [0]
                         and not PROMPTS and not tried
                         and view.buf.failed == "missing"
                         and not os.access(path, os.W_OK))
            check("row 167: Overwrite, %s, his atomic_save %s%s: %s" % (
                      route, "true" if his else "false",
                      "" if reached else ", a view Y has not reached",
                      "the T-child, U only, no W and no retry" if atomic_on
                      else "each pre holds, each post releases before W, "
                      "the retry refused at its hold"),
                  shape and not went and not landed and BOXES == [path]
                  and read(path) == before and not ours()
                  and view.file_name() == path and view.is_dirty()
                  and unwritten(view) == 1,
                  "went=%s pres=%r posts=%r %r writes=%d/%d boxes=%d "
                  "failed=%s" % (went, at_pre, posted, PROMPTS, landed, tried,
                                 len(BOXES), view.buf.failed))
            writable(path)


@row(171)
def _():
    # A17 (14.23.17.1, C-35): a refusal that found the PDF read-only reads
    # its cause again at its post, AFTER its hold is released. The first
    # post comes before W and keeps the read-only line; Overwrite's retry
    # is refused, and at its post the attribute is gone: "PdfPane: X is
    # writable now -- save again to write your marks", and the next ctrl+s
    # writes the mark once. Abbrechen keeps the read-only line. A cause the
    # re-read finds instead gets its own line (another program reading the
    # PDF meanwhile: "open in another program"). His atomic_save true: the
    # T-child, no W, no "writable now". Reverts: the re-read before the
    # release (it finds PdfPane's own hold: "open in another program"); the
    # line shown at the first post.
    now = "is writable now -- save again to write your marks"
    arms = (("Overwrite", False, "overwrite", False),
            ("Abbrechen", False, "abbrechen", False),
            ("Overwrite, another program reading it", False, "overwrite",
             True),
            ("Overwrite, his atomic_save true, Y on the view", True,
             "overwrite", False),
            ("Overwrite, his atomic_save true, a view Y has not reached", True,
             "overwrite", False))
    for arm, atomic_on, answer, reader in arms:
        reset()
        path, view, at_pre, at_post = overwrite_case(
            "writable now %s.pdf" % arm.replace(",", ""), atomic_on, answer,
            reader, reached="not reached" not in arm)
        name = os.path.basename(path)
        try:
            menu_save(view)
        finally:
            end_overwrite_case()
        lines = [text for _n, text in at_post]
        first = bool(lines) and "found it read-only" in lines[0]
        last = line(view)
        if arm.startswith("Overwrite") and "not reached" not in arm \
                and not reader:
            want = (len(lines) == 2 and first
                    and lines[1] == last == "PdfPane: %s %s" % (name, now))
            said = "read-only, then \"writable now\""
        elif reader:
            want = (len(lines) == 2 and first and lines[1] == last
                    and "found it open in another program" in last)
            said = "read-only, then the re-read cause's own"
        else:
            want = len(lines) == 1 and first and lines[0] == last
            said = "read-only, and no \"writable now\""
        check("row 171: %s: the line at each post %s" % (arm, said), want,
              "lines=%r" % lines)
        before = annots(path)
        ATOMIC[0] = False
        writable(path)
        ctrl_s(view)
        check("row 171: %s: then writable, ctrl+s writes the mark once, the "
              "line gone" % arm,
              annots(path) == before + 1 and not unwritten(view)
              and not line(view),
              "%d -> %d pending=%d line=%r" % (before, annots(path),
                                               unwritten(view), line(view)))


def has_y(view):
    """Does the view carry Y in its own layer (not his global setting)? Read
    from the layer itself: has() answers for his Preferences too."""
    return "atomic_save" in view.settings() \
        and view.settings().get("atomic_save") is False


@row(163)
def _():
    # Y (14.23.16.2, 14.23.17.3, 14.23.17.14; step 9b): on Windows, every
    # view of a keyed buffer carries atomic_save false in its own layer --
    # the birth, a Split View clone (on_activated, then on_clone), a view
    # in another group (on_activated alone), a restore (plugin_loaded's
    # sweep, before rebuild_views: the restored clone carries no key,
    # R28), an heir (attach) -- so with his atomic_save true Sublime's
    # atomic path, which leaves its temp file beside a held read-only PDF,
    # is never taken. Off Windows, no Y. Reverts: no view setting (Z18);
    # Y set off Windows (the gate removed); y_everywhere keyed on the
    # view's own pdf_pane_path (the restored clone).
    reset()
    ATOMIC[0] = True
    path = copy_of("y everywhere.pdf", SMALL)
    view, viewer = open_tab(path)
    born = has_y(view)
    split = clone(view)
    L.on_activated(split)
    L.on_clone(split)
    group = clone(view)
    L.on_activated(group)
    mark(viewer)
    read_only(path)
    before = listing(path)
    menu_save(view)
    left = [n for n in listing(path) if n not in before]
    check("row 163: Y on the birth, a clone, a view in another group: his "
          "atomic_save true, the refusal W then U, nothing beside the PDF",
          born and has_y(split) and has_y(group)
          and PROMPTS == [("W", os.path.basename(path))] and not left,
          "born=%s clone=%s group=%s %r left=%r" % (
              born, has_y(split), has_y(group), PROMPTS, left))
    writable(path)
    reset()
    ATOMIC[0] = True
    path = copy_of("y restored.pdf", SMALL)
    new_host()
    restored_view = sublime_restored(path, marks=0, dirty=False)
    restored_clone = clone(restored_view)    # no key (R28), no Y
    V.y_sweep()                              # plugin_loaded, then rebuilt
    rebuilt()
    wait_for(lambda: loaded(restored_view))
    check("row 163: a restore: the sweep puts Y on the keyed view and on "
          "its restored clone, which carries no key",
          has_y(restored_view) and has_y(restored_clone),
          "view=%s clone=%s" % (has_y(restored_view), has_y(restored_clone)))
    reset()
    ATOMIC[0] = True
    path = copy_of("y heir.pdf", SMALL)
    view, viewer = open_tab(path)
    heir = clone(view)                       # never activated: no hook
    close(view, "nein")
    sublime.drain()
    wait_for(lambda: loaded(heir))
    check("row 163: an heir: attach puts Y on it", has_y(heir),
          "heir=%s" % has_y(heir))
    reset()
    WINDOWS[0] = False
    path = copy_of("y off windows.pdf", SMALL)
    view, viewer = open_tab(path)
    other = clone(view)
    L.on_activated(other)
    L.on_clone(other)
    V.y_sweep()
    check("row 163: off Windows, no Y: atomic_save follows his own setting",
          "atomic_save" not in view.settings()
          and "atomic_save" not in other.settings(),
          "view=%r clone=%r" % (dict(view.settings()), dict(other.settings())))


@row(189)
def _():
    # (C) C-1/C-3 (his decision 2026-10-30, F1 = (i) "allow"; was D-12's
    # refusal): a Save As onto an existing other spelling of the PDF -- a
    # hard link, an 8.3 name, subst Q:, mapped R:, \\localhost\c$ -- is the
    # landed Save As: Sublime writes, and the copy (the PDF as read at the
    # pre plus his mark) goes over it, so the PDF ends annotated; no
    # refusal, and no line says the PDF is unchanged (C-2: "same").
    # The model maps each spelling to the PDF's own file, in its stat and in
    # its write (check-2 F13): a hard link, else a symlink. A case alias in
    # a folder that ignores case is names_the_pdf's "same file" and is never
    # refused: the own route, the mark written into the PDF, no box (R38
    # (d)). Revert: D-12 back (each alias refused as "that is X itself").
    for alias in ("a hard link", "an 8.3 name", "subst Q:", "mapped R:",
                  "\\\\localhost\\c$"):
        reset()
        path = copy_of("thesis.pdf", SMALL)
        before = read(path)
        view, viewer = open_tab(path)
        mark(viewer)
        place = folder()
        spelled = os.path.join(place, "thesis.pdf")
        if alias == "a hard link":
            os.link(path, spelled)
        else:
            os.symlink(path, spelled)
        marks = annots(path)
        said = save_as(view, spelled)
        run_for(1500)
        check("row 189: (C), a Save As onto %s of the PDF: the landed Save "
              "As -- the PDF a PDF with the mark, no refusal, no 'unchanged'"
              % alias, read(path)[:5] == b"%PDF-" and annots(path) == marks + 1
              and not BOXES and unwritten(view) == 0
              and not any("itself" in m or "is unchanged" in m for m in said),
              "marks %d -> %d boxes=%d %r" % (marks, annots(path), len(BOXES),
                                              said[-2:]))
    reset()
    path = copy_of("thesis.pdf", SMALL)
    alias = spelling(path, "Thesis.pdf")
    ignoring_case(os.path.dirname(path))
    view, viewer = open_tab(path)
    before = annots(path)
    mark(viewer)
    said = save_as(view, alias)
    check("row 189: a case alias in a folder that ignores case (R38 (d)): "
          "never refused; the mark written into the PDF, no box",
          annots(path) == before + 1 and not BOXES
          and not any("itself" in m for m in said),
          "%d -> %d boxes=%d %r" % (before, annots(path), len(BOXES),
                                    said[-1:]))


def restart():
    """A hot-exit restart: the plugin host's Viewers gone, the tabs and
    their settings kept as the session has them, then a new host's first
    load of boot.py, its plugin_loaded's rebuild included
    (reloads.restart)."""
    reloads.restart()
    sublime.drain()


@row(202)
def _():
    # 14.23.17.18 L (step 8c; R38's finding, 3/3 on \\wsl.localhost): a
    # rename by Sublime's rename_file, then a restart with no save between:
    # the tab's key the gone name, its file_name() the new one. Attach
    # follows by follow_rename's one rule, with the identity the session
    # kept (pdf_pane_identity): (a) a case-only rename in a case-sensitive
    # folder, (b) a rename to another name -- the mark list kept, ctrl+s
    # writes it once into the renamed file; (c) a file_name() naming
    # another file (a decoy left by a crash in a gap, a different
    # Thesis.pdf): no follow, "not there right now", nothing written; (d)
    # no identity recorded (a session before this build): no follow, as
    # before; (e) a clone heir, handed the identity, follows too. Reverts:
    # no follow at attach ((a), (b)); a follow without the identity ((c));
    # the identity not persisted ((a)); not handed over ((e)).
    for case, new_name in (("(a) a case-only rename", "Thesis.pdf"),
                           ("(b) a rename to another name", "final.pdf"),
                           ("(e) a clone heir", "Thesis.pdf")):
        reset()
        path = copy_of("thesis.pdf", SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        if case.startswith("(e)"):
            # The original closes and hands the keys over; the rename and
            # the restart come before the heir's own Viewer has recorded
            # anything: what it follows by is what hand_over carried.
            # The heir's own attach held (since 15f it runs inside the
            # close), so the identity can only be the one hand_over carried.
            heir = clone(view)
            finish = V.finish_hand_over
            V.finish_hand_over = lambda *a, **k: None
            try:
                close(view, "nein")
            finally:
                V.finish_hand_over = finish
            if heir.settings().get("pdf_pane_path") != path \
                    or V.for_view(heir) is not None:
                raise RuntimeError("the heir is not a kept tab of %s" % path)
            view, viewer = heir, None
        WIN.active = view
        palette_rename(WIN, new_name)
        new = os.path.join(os.path.dirname(path), new_name)
        said = console(restart)
        wait_for(lambda: loaded(view))
        before = annots(new)
        followed = (view.settings().get("pdf_pane_path") == new
                    and "was renamed to %s -- this tab follows it" % new_name
                    in said and unwritten(view) == 1
                    and view.name() == new_name)
        caption = view.name()               # before ctrl+s renames it too
        ctrl_s(view)
        check("row 202 %s, then a restart: attach follows it, the caption "
              "with it; ctrl+s writes the mark once into %s" % (case,
                                                                 new_name),
              followed and annots(new) == before + 1 and not unwritten(view),
              "followed=%s caption=%r %d -> %d said=%r" % (
                  followed, caption, before, annots(new), said[-160:]))
    for other in ("a decoy left by a crash", "a different Thesis.pdf"):
        reset()
        path = copy_of("thesis.pdf", SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        if other == "a decoy left by a crash":
            elsewhere = os.path.join(TEMP, "pdfpane-save-crashed.txt")
            with open(elsewhere, "w") as fh:
                fh.write("\n" * 3)
        else:
            elsewhere = os.path.join(os.path.dirname(path), "Thesis.pdf")
            shutil.copy(SMALL, elsewhere)
        theirs = read(elsewhere)
        os.remove(path)
        view.buf.name = elsewhere
        said = console(restart)
        sublime.drain()
        check("row 202 (c) the old name gone, file_name() %s: no follow, "
              "\"not there right now\", nothing written there" % other,
              view.settings().get("pdf_pane_path") == path
              and "is not there right now" in said
              and read(elsewhere) == theirs and V.for_view(view) is None,
              "key=%s said=%r" % (os.path.basename(
                  view.settings().get("pdf_pane_path")), said[-160:]))
        if os.path.exists(elsewhere) and elsewhere.startswith(TEMP):
            os.remove(elsewhere)
        view.buf.name = path                # no tab left at a decoy
    reset()
    path = copy_of("thesis.pdf", SMALL)
    view, viewer = open_tab(path)
    WIN.active = view
    palette_rename(WIN, "Thesis.pdf")
    view.settings().erase("pdf_pane_identity")      # a pre-build session
    said = console(restart)
    sublime.drain()
    check("row 202 (d) no identity recorded: no follow, as before",
          view.settings().get("pdf_pane_path") == path
          and "is not there right now" in said, repr(said[-160:]))


@row(209)
def _():
    # Review F8: pdf_pane_identity is kept as strings, every digit of a
    # 128-bit st_ino and an st_mtime_ns beyond 2**53 (savenet.identity_text),
    # and writing it never fails an open: Viewer.stat() runs first in every
    # one. (a) The stored value is the stat's identity as text. (b) UNREAL
    # option: the setting's set raises (as a too-large int might): the PDF
    # still opens, and a mark is written by ctrl+s. Reverts: the ints kept
    # ((a)); the guard off ((b): the open fails).
    reset()
    path = copy_of("identity text.pdf", SMALL)
    view, viewer = open_tab(path)
    stored = view.settings().get("pdf_pane_identity")
    check("row 209 (a): pdf_pane_identity is the stat's identity, as text",
          isinstance(stored, list) and all(isinstance(n, str) for n in stored)
          and savenet.identity_of_text(stored)
          == savenet.identity(os.stat(path)), repr(stored))
    reset()
    path = copy_of("identity raises.pdf", SMALL)
    real_set = sublime._Settings.set

    def refusing(self, key, value):
        if key == "pdf_pane_identity":
            raise OverflowError("planted (the probe): int too large")
        return real_set(self, key, value)
    sublime._Settings.set = refusing
    try:
        try:
            said = console(lambda: open_tab(path))
        except Exception as e:      # the open itself failed
            said = repr(e)
    finally:
        sublime._Settings.set = real_set
    opened = [v for v in WIN.views_ if v.file_name() == path]
    view = opened[0] if opened else None
    viewer = V.for_view(view) if view is not None else None
    ok = viewer is not None and viewer.layout is not None
    if ok:
        before = annots(path)
        mark(viewer)
        ctrl_s(view)
        ok = annots(path) == before + 1 and not unwritten(view)
    check("row 209 (b): the identity's setting raising: the PDF opens, and "
          "ctrl+s writes its mark", ok, repr(said)[-200:])


@row(210, ORDERS)
def _(route, order):
    # Review F8 7: a mirror item with no rectangles (damaged, or edited by
    # hand) beside a good one, loaded after a plugin reload. ctrl+s writes
    # the good one and leaves the damaged one out, with a console line;
    # the tab ends clean, and the next save is not blocked. Revert: the
    # rectless addition sent (the script throws and every save fails).
    reset()
    path = copy_of("rectless mirror.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    before = annots(path)
    items = [{"op": "add", "text": None, "page": 0, "kind": "Highlight",
              "rects": [[72.0, 72.0, 200.0, 90.0]], "contents": "",
              "colour": [1.0, 1.0, 0.0], "serial": "good"},
             {"op": "add", "text": None, "page": 0, "kind": "Highlight",
              "rects": [], "contents": "", "colour": [1.0, 1.0, 0.0],
              "serial": "damaged"}]
    view.settings().set("pdf_pane_pending", items)
    reloaded(210, route, order)
    wait_for(lambda: loaded(view))
    viewer = V.for_view(view)
    annots_ready(viewer)
    said = console(lambda: ctrl_s(view))
    first = annots(path)
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))
    ctrl_s(view)
    check("row 210: a rectless mirror item is left out and said; the good "
          "one is written, and the next save is not blocked",
          first == before + 1 and annots(path) == before + 2
          and "has no place on the page" in said
          and not unwritten(view) and not view.is_dirty(),
          "%d -> %d -> %d said=%r" % (before, first, annots(path),
                                     said[-200:]))


@row(211)
def _():
    # 15a (A36, R16 (a)): another program replaces the PDF right after a
    # save's read-back was issued (+0, the read under way), with and
    # without the find panel's host line. The read lands with the old
    # file, whose identity is not the disk's: the read is issued again and
    # the hold stays, so a mark right after that landing is refused with
    # the line; once a read lands over the unchanged file the hold ends,
    # and a mark makes the tab dirty; Sublime's watcher (the model's, 2 s)
    # sees its state equal the disk: no "changed on disk" (row 140).
    # Revert: the read-back ends at its first landing whatever the identity
    # (the mark made over the old file's state, and the model's C).
    for host in (False, True):
        reset()
        path = copy_of("replaced in read %s.pdf" % host)
        view, viewer = open_tab(path)
        if host:
            lay_host(view, viewer, "theorem")
        mark(viewer)
        reverts, at_landing = [], []
        real_run = view.run_command

        def run_command(name, args=None, real=real_run, path=path):
            result = real(name, args)
            if name == "revert":
                reverts.append(sublime._now[0])
                if len(reverts) == 1:
                    another_program_replaces(path, FIXTURE)
            return result
        view.run_command = run_command
        real_done = V.read_back_done

        def done(v, real=real_done, viewer=viewer):
            ended = real(v)
            if not at_landing and reverts:
                # A mark the moment the first read has landed.
                del STATUS[:]
                held = len(viewer.pending)
                viewer._highlight_done(0, ("word", ELSEWHERE), None)
                at_landing.append((len(viewer.pending) == held,
                                   any("being read back" in m
                                       for m in STATUS)))
            return ended
        V.read_back_done = done
        try:
            menu_save(view)
            run_for(4000)
        finally:
            V.read_back_done = real_done
            view.run_command = real_run
        settled = not V.reading_back(view)
        viewer._highlight_done(0, ("word", ELSEWHERE), None)
        made = unwritten(view) == 1 and view.is_dirty()
        run_for(2500)
        refused = at_landing[0] if at_landing else (None, None)
        check("row 211: a replace during the read-back%s: the read issued "
              "again, a mark at its first landing refused, then the hold "
              "ends and a mark goes dirty, no box" % (
                  " (with the host line)" if host else ""),
              len(reverts) >= 2 and refused == (True, True) and settled
              and made and not CHANGED,
              "reverts=%d at-landing=%r settled=%s made=%s changed=%r" % (
                  len(reverts), refused, settled, made, CHANGED))


@row(212)
def _():
    # 15c (A38): auto-open never acts on a view of a PdfPane buffer. (a) A
    # Split View clone of a PdfPane tab, then a save and its read-back --
    # the clone's first read, which fires its on_load and on_load_async
    # (the model's first-read rule): the clone stays, no new tab, the
    # original's Viewer unchanged. (b) The original closed first (the heir
    # keyed), then a save and its read: the heir stays. (c) The control: a
    # .pdf opened as text, no PdfPane view of its buffer, becomes PdfPane's
    # and its binary tab closed. Revert: today's `pdf_pane` test alone
    # ((a) the clone closed; (b) a fresh tab).
    for case in ("(a) a clone", "(b) the heir"):
        reset()
        path = copy_of("clone read %s.pdf" % case[:3])
        view, viewer = open_tab(path)
        other = clone(view)
        mark(viewer)
        if case.startswith("(b)"):
            close(view, "nein")
            sublime.drain()
            wait_for(lambda: V.for_view(other) is not None
                     and V.for_view(other).layout is not None)
            run_for(1500)
            keeper = other
        else:
            keeper = view
        tabs = len([v for v in WIN.views_ if v.valid])
        kept_viewer = V.for_view(keeper)
        menu_save(keeper)
        run_for(4000)
        wait_for(lambda: not other.valid, seconds=3)   # an auto-open's close
        run_for(500)
        check("row 212 %s: a save's read-back reaches it first: it stays, no "
              "new tab, the Viewer unchanged" % case,
              other.valid and len([v for v in WIN.views_ if v.valid]) == tabs
              and V.for_view(keeper) is kept_viewer and keeper.valid,
              "clone valid=%s tabs %d -> %d viewer same=%s" % (
                  other.valid, tabs, len([v for v in WIN.views_ if v.valid]),
                  V.for_view(keeper) is kept_viewer))
    reset()
    path = copy_of("opened as text.pdf")
    with open(path, "rb") as fh:
        raw = fh.read().decode("latin-1")
    buf = Buf(path, raw, modified=False, scratch=False)
    buf.state = ("read", path)
    binary = View(buf, WIN)
    L.on_load(binary)
    wait_for(lambda: loaded(binary))
    run_for(1500)
    pdfpane = [v for v in WIN.views_ if v.valid
               and v.settings().get("pdf_pane_path") == path]
    check("row 212 (c): a .pdf opened as text becomes PdfPane's, in the same "
          "tab", binary.valid and pdfpane == [binary]
          and V.for_view(binary) is not None,
          "valid=%s pdfpane tabs=%d" % (binary.valid, len(pdfpane)))


@row(213)
def _():
    # 15b DECLINED (F1-ii, his decision 2026-10-30; was C-53, R43): another
    # program's handle on the PDF, PdfPane's hold not to be had, is the
    # T-child whatever that handle shares -- the PDF is never named while
    # another program can let go of it. (a) A writer sharing reading only:
    # the T-child, nothing tried at the PDF, the PDF unchanged, the mark
    # kept (a focus-lost close by ctrl+w gives the T-child's prompts, the
    # declared cascade, X-WRITER). (b) A writer sharing writes, a flush that
    # fails: the T-child. (c) The writer closing in the window: the PDF is
    # never named, so no write can land. (d) A large PDF (RESCUE_LIMIT is
    # gone with (C)): the T-child.
    # (e), (f): G4's path and an exclusive writer, the T-child. Revert: 15b
    # restored ((a): the write tried at the PDF; (c): it lands).
    def writer(path, shares_writes):
        handle = WINAPI.CreateFile(
            path, GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | (FILE_SHARE_WRITE if shares_writes else 0),
            0, 3, 0, 0)
        FOREIGN.add(handle)
        return handle

    def done():
        for handle in list(FOREIGN):
            WINAPI.CloseHandle(handle)
            FOREIGN.discard(handle)

    for route in ("File > Save", "a focus-lost close by ctrl+w"):
        reset()
        path = copy_of("deny-write writer %s.pdf" % route[:6])
        view, viewer = open_tab(path)
        mark(viewer)
        before = read(path)
        writer(path, False)
        del LOG[:]
        try:
            if route == "File > Save":
                went = menu_save(view)
            else:
                FOCUS_LOST[0] = True
                WIN.active = view
                went = close(view, "abbrechen") == "closed"
        finally:
            done()
        tried, landed = writes_at(path)
        prompts = [p[0] for p in PROMPTS]
        check("row 213 (a) a writer sharing reading only, %s: the T-child "
              "(F1-ii), nothing tried at the PDF, the PDF unchanged, the mark "
              "kept" % route,
              not went and not tried and not landed and read(path) == before
              and not ours() and unwritten(view) == 1 and view.is_dirty(),
              "went=%s writes=%d/%d prompts=%r boxes=%d holds=%r" % (
                  went, landed, tried, PROMPTS, len(BOXES), ours()))
    reset()
    path = copy_of("sharing writer.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    before = read(path)
    writer(path, True)
    flush_fails(path)               # a writer that shares writes lets the
    del LOG[:]                      # flush write: refused here for another
    try:                            # cause, its hold not to be had
        went = menu_save(view)
    finally:
        BACKEND.write_fails = None
        done()
    tried, landed = writes_at(path)
    check("row 213 (b) a writer sharing writes: the T-child, nothing written "
          "at the PDF", not went and not tried and read(path) == before
          and unwritten(view) == 1,
          "went=%s writes=%d/%d" % (went, landed, tried))
    reset()
    path = copy_of("writer closes.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    before = read(path)
    writer(path, False)
    real_retarget = view.retarget

    def retarget(name, real=real_retarget):
        real(name)
        if name == path:
            done()                      # it closes in the window
    view.retarget = retarget
    del LOG[:]
    try:
        said = console(lambda: menu_save(view))
        run_for(500)
    finally:
        view.retarget = real_retarget
        done()
    tried, landed = writes_at(path)
    check("row 213 (c) a writer that would close in the window: the PDF is "
          "never named (F1-ii), nothing tried or landed there, nothing to undo",
          not tried and not landed and read(path) == before
          and "was undone" not in said and unwritten(view) == 1,
          "writes=%d/%d said=%r" % (landed, tried, said[-200:]))
    reset()
    path = copy_of("deny-write over the limit.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    before = read(path)
    writer(path, False)
    del LOG[:]
    try:
        went = menu_save(view)
    finally:
        done()
    tried, landed = writes_at(path)
    check("row 213 (d) a writer sharing reading only, no size gate: the "
          "T-child", not went and not tried and read(path) == before,
          "went=%s writes=%d/%d" % (went, landed, tried))
    # (e) Review round 3's row 910: G4's path -- a raise after the divert
    # -- with a writer sharing reading only, closing the moment the tab is
    # named at the PDF: the T-child (F1-ii), the PDF never named. (f) Row
    # 911: an exclusive writer (sharing nothing: the probe answers 32 too),
    # which denies reading as well -- the T-child, nothing written at the
    # PDF. The model: pdfpane's open() obeys the model's share modes for
    # reading.
    import builtins

    def model_open(name, mode="r", *args, **kwargs):
        if "r" in mode and "+" not in mode and os.path.exists(name) and \
                WINAPI.refuses(os.path.realpath(name), GENERIC_READ):
            raise SharingViolation(13, "sharing violation (model)", name)
        return builtins.open(name, mode, *args, **kwargs)
    for case in ("(e) G4's path", "(f) an exclusive writer"):
        reset()
        path = copy_of("deny-write %s.pdf" % case[:3])
        view, viewer = open_tab(path)
        mark(viewer)
        before = read(path)
        handle = WINAPI.CreateFile(
            path, GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ if case.startswith("(e)") else 0, 0, 3, 0, 0)
        FOREIGN.add(handle)
        fired = []
        real_divert, real_retarget = L._divert, view.retarget

        def once(*a, real=real_divert, **k):
            if not fired:
                fired.append(1)
                real(*a, **k)
                raise RuntimeError("planted (the probe): after the divert")
            return real(*a, **k)

        def retarget(name, real=real_retarget, path=path):
            real(name)
            if name == path:
                done()              # the other program closes in the window
        if case.startswith("(e)"):
            L._divert = once
        else:
            P.open = model_open
        view.retarget = retarget
        del LOG[:]
        try:
            said = console(lambda: menu_save(view))
            run_for(500)
        finally:
            L._divert = real_divert
            view.retarget = real_retarget
            if hasattr(P, "open") and P.open is model_open:
                del P.open
            done()
        tried, landed = writes_at(path)
        check("row 213 %s, the writer closing in the window: the T-child "
              "(F1-ii), nothing tried at the PDF, the PDF as it was" % case,
              read(path) == before and unwritten(view) == 1 and not tried
              and (fired or case.startswith("(f)")),
              "writes=%d/%d same=%s said=%r" % (landed, tried,
                                                read(path) == before,
                                                said[-300:]))


@row(214)
def _():
    # (C) C-1 (was 15e, A40): a Save As onto an existing target whose
    # identity is unknown is the landed Save As. (a) A C:\ tab onto its
    # \\wsl.localhost\...\mnt\c spelling (the model: the alias reaches the
    # PDF, its stat raises PermissionError 13) and (b) \\wsl$ against
    # \\wsl.localhost for a 9p PDF (both st_dev 0): Sublime's page lines
    # land on the PDF through the alias, then the copy goes over them -- the
    # PDF ends annotated, and no line says it is unchanged (C-2:
    # "unknown"). (c) A real different target of unknown identity: the copy
    # over it, the PDF unchanged. Revert: 15e back ((a), (b): refused).
    for case in ("(a) the mnt\\c spelling", "(b) a 9p alias",
                 "(c) a different 9p file"):
        reset()
        path = copy_of("alias %s.pdf" % case[:3], SMALL)
        before = read(path)
        view, viewer = open_tab(path)
        mark(viewer)
        place = folder()
        spelled = os.path.join(place, "thesis.pdf")
        if case.startswith("(c)"):
            with open(spelled, "wb") as fh:
                fh.write(b"his other file\n")
            NINEP.update((spelled, path))
        else:
            os.symlink(path, spelled)
            if case.startswith("(a)"):
                UNSTATTABLE.add(spelled)
            else:
                NINEP.update((spelled, path))
        marks = annots(path)
        got = []
        printed = console(lambda: got.append(save_as(view, spelled)))
        said = got[0]
        run_for(1500)
        if case.startswith("(c)"):
            ok = (read(path) == before and is_pdf_any(spelled)
                  and annots(spelled) == annots(path) + 1
                  and not any("itself" in m for m in said))
        else:
            ok = (read(path)[:5] == b"%PDF-" and annots(path) == marks + 1
                  and unwritten(view) == 0
                  and not any("itself" in m or "is unchanged" in m
                              for m in said))
        check("row 214 %s: a Save As onto a target of unknown identity" % case,
              ok, "pdf intact=%s name=%s annots %d/%d said=%r" % (
                  read(path) == before, os.path.basename(view.file_name()),
                  annots(path), annots(spelled), said[-2:]))


@row(218)
def _():
    # 15g, the attack's side note (F2 there), with master's 35e981b rule
    # taken at the merge, as (C) leaves it: the belt (C-8) and 15e's alias
    # check (C-1) are out, so nothing reads "untouched" any more; the rows
    # stay as the outcomes they pinned. Over a PDF with a byte order mark
    # before its header: (a) a File > Save with nothing to write leaves the
    # PDF untouched -- no write, no "undone" line; (b) a Save As onto a
    # different 9p file of unknown identity (row 214 (c)) goes over it. (c)
    # Master's review F1: page lines holding the find's host line, planted
    # over the PDF after Sublime's write: X-API (C-10), nothing put back.
    # (d) The merge review's row 920, a BOM PDF another program rewrote in
    # the save's gap: his new version is left, nothing said undone; (e) the
    # same in a Save As onto a target of unknown identity: not refused as
    # "that is X itself"; (f) its row 921, a survivor's save landing as page
    # lines holding the real decoys.layout("%PDF") host line: X-API. Neither
    # (c)'s nor (f)'s plant is the measured route (batch 1 item 1, RIG-1):
    # they assert nothing about the write-nothing warning, which row 247
    # (a) and (i) carry.
    reset()
    path = copy_of("bom belt.pdf", SMALL)
    data = read(path)
    with open(path, "wb") as fh:
        fh.write(b"\xef\xbb\xbf" + data)
    view, viewer = open_tab(path)
    before, stamp = read(path), os.stat(path).st_mtime_ns
    printed = console(lambda: (menu_save(view), run_for(2500)))
    check("row 218 (a) a PDF with a byte order mark, File > Save with nothing "
          "to write: the PDF untouched, nothing said undone",
          read(path) == before and os.stat(path).st_mtime_ns == stamp
          and "was undone" not in printed,
          "same=%s stamp=%s undone=%s" % (
              read(path) == before, os.stat(path).st_mtime_ns == stamp,
              "was undone" in printed))
    reset()
    path = copy_of("bom alias.pdf", SMALL)
    data = read(path)
    with open(path, "wb") as fh:
        fh.write(b"\xef\xbb\xbf" + data)
    before = read(path)
    view, viewer = open_tab(path)
    spelled = os.path.join(folder(), "thesis.pdf")
    with open(spelled, "wb") as fh:
        fh.write(b"his other file\n")
    NINEP.update((spelled, path))
    # No mark: mutool writes none into a repaired file ("Can't do
    # incremental writes on a repaired file"), so the copy is the PDF's.
    said = save_as(view, spelled)
    run_for(1500)
    check("row 218 (b) a PDF with a byte order mark, Save As onto a different "
          "file of unknown identity: the copy goes over it, the PDF unchanged",
          read(path) == before and read(spelled) == before
          and not any("itself" in m for m in said),
          "same=%s copy=%s said=%r" % (
              read(path) == before, read(spelled) == before, said[-2:]))
    reset()
    path = copy_of("host line belt.pdf", SMALL)
    view, viewer = open_tab(path)
    before = read(path)
    landed = []

    def over_the_pdf(at, path=path):
        if not landed:
            landed.append(at)
            with open(path, "wb") as fh:
                fh.write(b"\n\n%PDF search hit\n\n")
    AFTER_WRITE.append(over_the_pdf)
    printed = console(lambda: (menu_save(view), run_for(2500)))
    check("row 218 (c) page lines landing on the PDF past the checked divert "
          "(X-API, C-10): the belt is out (C-8), nothing puts it back and "
          "nothing says it did", landed and read(path) != before
          and "was undone" not in printed and "as it was" not in printed,
          "landed=%r same=%s undone=%s" % (landed, read(path) == before,
                                            "was undone" in printed))
    reset()
    path = copy_of("bom rewritten.pdf", SMALL)
    data = read(path)
    with open(path, "wb") as fh:
        fh.write(b"\xef\xbb\xbf" + data)
    view, viewer = open_tab(path)
    newer = b"\xef\xbb\xbf" + data + b"\n% a newer version\n"
    done = []

    def rewrite(at, path=path):
        if not done:
            done.append(at)
            with open(path, "wb") as fh:
                fh.write(newer)
    AFTER_WRITE.append(rewrite)
    printed = console(lambda: (menu_save(view), run_for(2500)))
    check("row 218 (d) (the merge review's row 920) a BOM PDF another program "
          "rewrote in the gap: his new version is left, nothing said undone",
          done and read(path) == newer and "was undone" not in printed,
          "rewrote=%r newer_left=%s undone=%s" % (
              done, read(path) == newer, "was undone" in printed))
    reset()
    path = copy_of("bom rewritten alias.pdf", SMALL)
    data = read(path)
    with open(path, "wb") as fh:
        fh.write(b"\xef\xbb\xbf" + data)
    view, viewer = open_tab(path)
    newer = b"\xef\xbb\xbf" + data + b"\n% a newer version\n"
    spelled = os.path.join(folder(), "thesis.pdf")
    with open(spelled, "wb") as fh:
        fh.write(b"his other file\n")
    NINEP.update((spelled, path))
    done = []

    def rewrite_pdf(at, path=path):
        if not done:
            done.append(at)
            with open(path, "wb") as fh:
                fh.write(newer)
    AFTER_WRITE.append(rewrite_pdf)
    said = save_as(view, spelled)
    run_for(1500)
    check("row 218 (e) the same in a Save As onto a target of unknown "
          "identity: his new version left, not refused as \"that is X "
          "itself\"", done and read(path) == newer
          and not any("itself" in m for m in said),
          "rewrote=%r newer_left=%s said=%r" % (
              done, read(path) == newer, said[-2:]))
    from PdfPane.core import decoys as D
    reset()
    path, view, viewer, heir = survivor("r921 host.pdf", marks=False)
    before = read(path)
    junk = ("\n " + D.layout("%PDF").text + "\n" * 60).encode("utf-8")
    done = []

    def over(at, path=path):
        if not done:
            done.append(at)
            with open(path, "wb") as fh:
                fh.write(junk)
    AFTER_WRITE.append(over)
    with no_event_adoption():
        printed = console(lambda: (ctrl_s(heir), run_for(2500)))
    check("row 218 (f) (the merge review's row 921) a survivor's save landing "
          "as page lines past the checked divert (X-API): nothing put back, "
          "nothing said", done and read(path) != before
          and "was undone" not in printed and "as it was" not in printed,
          "planted=%s same=%s undone=%s" % (bool(done), read(path) == before,
                                            "was undone" in printed))

@row(221)
def _():
    # (C) commit 1, C-8 and C-9: the belt is out; the pre reads back each
    # of its retargets before the flush, by the existing name rules. (a) A
    # divert that does not take: refused before the flush (IX here, its
    # hold holding), the marks unwritten, the PDF untouched, and its line.
    # (b) IX's retarget onto the PDF that does not take: ONE re-refusal,
    # then the chain stops with "could not confirm". (c) The T-child's
    # retarget to REFUSAL that does not take, off Windows: the same. (d) A
    # refusal whose retarget takes on the re-refusal: confirmed, no line.
    # (e) C-9: a save reaching a keyed tab under a name nothing recognises
    # is refused at the T-child, with its line. Reverts: no divert check
    # ((a): flushed into a PDF Sublime then writes); no confirmation ((b),
    # (c): no line); an endless chain ((b): more than two tries).
    def ignoring(view, pattern, takes_after=None):
        real = view.retarget
        tries = []

        def retarget(name, real=real):
            if pattern(name):
                tries.append(name)
                if takes_after is None or len(tries) <= takes_after:
                    return                      # it does not take
            real(name)
        view.retarget = retarget
        return real, tries

    for case in ("(a) the divert", "(b) IX", "(c) the T-child",
                 "(d) taken again", "(e) the pass-through"):
        reset()
        path = copy_of("c8 %s.pdf" % case[:3])
        view, viewer = open_tab(path)
        mark(viewer)
        before = read(path)
        real = None
        if case.startswith("(a)"):
            real, tries = ignoring(view, savenet.names_a_decoy)
        elif case.startswith("(b)"):
            flush_fails(path)
            real, tries = ignoring(view, lambda name, path=path: name == path)
        elif case.startswith("(c)"):
            flush_fails(path)
            WINDOWS[0] = False
            real, tries = ignoring(view, savenet.names_the_refusal)
        elif case.startswith("(d)"):
            flush_fails(path)
            real, tries = ignoring(view, lambda name, path=path: name == path,
                                   takes_after=1)
        else:
            real_test = L._is_save_as
            L._is_save_as = lambda v, ours: False
            view.retarget(os.path.join(os.path.dirname(path), "other.pdf"))
            tries = []
        del LOG[:]
        try:
            printed = console(lambda: (menu_save(view), run_for(500)))
        finally:
            if real is not None:
                view.retarget = real
            if case.startswith("(e)"):
                L._is_save_as = real_test
            BACKEND.write_fails = None
            WINDOWS[0] = True
        tried, landed = writes_at(path)
        ok = {
            "(a)": "did not move this save to its temp file" in printed
            and unwritten(view) == 1 and read(path) == before and not landed,
            "(b)": len(tries) == 2 and "could not confirm where Sublime will "
            "write this save" in printed and read(path) == before,
            "(c)": len(tries) == 2 and "could not confirm where Sublime will "
            "write this save" in printed and read(path) == before,
            "(d)": len(tries) == 2 and "could not confirm" not in printed
            and read(path) == before,
            "(e)": "under a name it does not recognise" in printed
            and "it was refused" in printed and read(path) == before}[case[:3]]
        check("row 221 %s: C-8/C-9's check and its line" % case, ok,
              "tries=%d writes=%d/%d unwritten=%d printed=%r" % (
                  len(tries), landed, tried, unwritten(view), printed[-300:]))


@row(222)
def _():
    # (C) commit 2, C-2: one identity answer, asked at the post for every
    # target before any unlink, drives only the lines -- "<pdf> is
    # unchanged" for "different" alone. The success line: (a) a target
    # Sublime created (reads "different" by its own stat); (b) an existing
    # different file; (c) the PDF under a hard link ("same": the PDF ends
    # annotated); (d) a different 9p file (st_dev 0, "unknown"); (e) a
    # different file whose stat fails ("unknown", unreadable). The failure
    # line, the copy-over failing at its open: (f) onto an existing
    # different file; (g) onto the hard link; (h) onto a target Sublime
    # created, which the failure path then unlinks -- asked after the
    # unlink it would read "unknown". (g) says C-7's line (F-B). Reverts:
    # "unchanged" whatever the answer ((c)-(e), (g)); the answer asked
    # after the unlink ((h)).
    for case in ("(a) created", "(b) different", "(c) same", "(d) unknown",
                 "(e) unreadable", "(f) different, the copy fails",
                 "(g) same, the copy fails", "(h) created, the copy fails"):
        reset()
        path = copy_of("c2 %s.pdf" % case[:3], SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        marks = annots(path)
        target = os.path.join(folder(), "target.pdf")
        if "same" in case:
            os.link(path, target)
        elif "created" not in case:
            with open(target, "wb") as fh:
                fh.write(b"his other file\n")
        if case.startswith("(d)"):
            NINEP.update((target, path))
        elif case.startswith("(e)"):
            UNSTATTABLE.add(target)
        undo = (copy_over_fails("at the open") if "fails" in case
                else (lambda: None))
        try:
            said = save_as(view, target)
        finally:
            undo()
            NINEP.clear()
            UNSTATTABLE.clear()
        run_for(500)
        claims = any("%s is unchanged" % os.path.basename(path) in m
                     for m in said)
        different = case[:3] in ("(a)", "(b)", "(f)", "(h)")
        if case.startswith("(g)"):
            # F-B: onto the PDF itself, C-7's line naming its own path.
            done = any("%s holds the tab's page lines;" %
                       os.path.basename(path) in m and "copy that "
                       "file over %s" % path in m for m in said)
        elif "fails" in case:
            done = any("could not write target.pdf" in m for m in said)
        else:
            done = any("wrote target.pdf" in m for m in said)
        landed = (annots(path) == marks + 1 if "same" in case
                  and "fails" not in case else True)
        check("row 222 %s: the line says %s is unchanged %s" % (
                  case, os.path.basename(path),
                  "(\"different\")" if different else "nowhere"),
              done and claims == different and landed,
              "done=%s claims=%s marks %d -> %d said=%r" % (
                  done, claims, marks, annots(path), said[-2:]))


@row(223)
def _():
    # (C) commit 3, C-4 + C-5 + C-6 + C-11: the copy-over and its lines.
    # C-5's open: (a) another program holding the target for writing at the
    # post -- nothing written, the copy kept and named, Sublime's page lines
    # left and said; (b) a copy that fails part way: "an incomplete file",
    # the copy kept and named; (c) one that raises after its last byte: it
    # went over, the copy deleted. (d) A raise in the bookkeeping after it
    # went over, onto a different file: "your annotated PDF was written to",
    # never "incomplete" or "still unsaved"; the copy deleted, the marks
    # still pending for the PDF, which does not hold them. (e) The same onto
    # the PDF under a hard link: the marks it holds pending no more, so a
    # save after it writes none of them again. (f) No Viewer at the post,
    # onto a different file: the copy over it, the marks kept in the mirror.
    # (g) No Viewer, onto the hard link: the copy kept and named with C-7's
    # line, which names the PDF's own path. (h) A raise before the copy-over
    # (N4): the finally keeps and names the copy, "may hold". (i) C-6: the
    # tab's own line stays after the outcome and is replaced at the next
    # save. (j) C-11: an index that failed in the gap is "absent" after the
    # copy went over. Reverts: the copy deleted whatever ((a), (b), (g),
    # (h)); no default line ((h)); shutil.copyfile for the open ((a));
    # "incomplete" after a booking raise ((d)); no drop on "same" ((e)); the
    # no-Viewer copy onto any target ((g)); the key never erased ((i)); no
    # index reset ((j)).
    def kept():
        return [os.path.join(TEMP, n) for n in os.listdir(TEMP)
                if n.startswith("pdfpane-saveas-")]

    def names_copy(said, copies):
        return len(copies) == 1 and any(copies[0] in m for m in said)

    for case in ("(a) a writer at the post", "(b) part way",
                 "(c) after the last byte", "(d) a booking raise, different",
                 "(e) a booking raise, same", "(f) no Viewer, different",
                 "(g) no Viewer, same", "(h) a raise before the copy-over",
                 "(i) the tab's line", "(j) the index"):
        reset()
        path = copy_of("c3 %s.pdf" % case[:3], SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        marks = annots(path)
        target = os.path.join(folder(), "target.pdf")
        same = case.endswith("same")
        if same:
            os.link(path, target)
        elif case[:3] in ("(a)", "(b)"):
            # His file, which the Save As replaces: the failure path never
            # removes it, so what it holds afterwards is read and said.
            with open(target, "wb") as fh:
                fh.write(b"his old file\n")
        undo = []
        if case.startswith("(a)"):
            AFTER_WRITE.append(lambda at: at == target and another_program(
                target, writes=True))
        elif case.startswith("(b)"):
            undo.append(copy_over_fails("part way"))
        elif case.startswith("(c)"):
            undo.append(copy_over_fails("after the last byte"))
        elif "booking" in case:
            real_book = viewer._book

            def book(records, real=real_book):
                raise RuntimeError("planted (the probe): in the booking")
            viewer._book = book
            undo.append(lambda viewer=viewer: delattr(viewer, "_book"))
        elif "no Viewer" in case:
            AFTER_WRITE.append(lambda at: at == target and V.VIEWERS.pop(
                view.id(), None))
        elif case.startswith("(h)"):
            def raising(*args, **kwargs):
                raise RuntimeError("planted (the probe): before the copy-over")
            savenet.only_page_lines = raising
        elif case.startswith("(j)"):
            viewer.index_state = "failed"
        try:
            said = save_as(view, target)
        finally:
            for done in undo:
                done()
            release_others()
            savenet.only_page_lines = _only_page_lines
        run_for(500)
        copies = kept()
        status = view.get_status("pdfpane_saveas")
        if case.startswith("(a)"):
            ok = (names_copy(said, copies) and view.file_name() == path
                  and unwritten(view) == 1 and not is_pdf_any(target)
                  and any("could not write target.pdf" in m
                          and "is not a PDF: it holds what the Save As left "
                          "there" in m for m in said))
        elif case.startswith("(b)"):
            ok = (names_copy(said, copies) and unwritten(view) == 1
                  and any("holds an incomplete file" in m for m in said))
        elif case.startswith("(c)"):
            ok = (not copies and view.file_name() == target
                  and annots(target) == marks + 1
                  and any("wrote target.pdf" in m for m in said))
        elif case.startswith("(d)"):
            ok = (not copies and annots(target) == marks + 1
                  and view.file_name() == path and unwritten(view) == 1
                  and any("your annotated PDF was written to %s; PdfPane "
                          "could not finish updating the tab" % target in m
                          for m in said)
                  and not any("incomplete" in m or "still unsaved" in m
                              for m in said))
        elif case.startswith("(e)"):
            menu_save(view)
            run_for(2500)
            ok = (not copies and annots(path) == marks + 1
                  and unwritten(view) == 0
                  and any("your annotated PDF was written to" in m
                          for m in said))
        elif case.startswith("(f)"):
            ok = (not copies and annots(target) == marks + 1
                  and view.file_name() == path and unwritten(view) == 1
                  and annots(path) == marks
                  and any("wrote target.pdf with your marks and %s is "
                          "unchanged" % os.path.basename(path) in m
                          for m in said))
        elif case.startswith("(g)"):
            ok = (len(copies) == 1 and view.file_name() == path
                  and any("a Save As of %s was interrupted; your annotated "
                          "PDF is in %s. Close this tab without saving, copy "
                          "that file over %s, then reopen it" % (
                              os.path.basename(path), copies[0], path) in m
                          for m in said))
        elif case.startswith("(h)"):
            ok = (names_copy(said, copies)
                  and any("the Save As to target.pdf did not finish -- "
                          "target.pdf may hold the tab's page lines" in m
                          for m in said))
        elif case.startswith("(i)"):
            first = status
            menu_save(view)
            run_for(2500)
            ok = ("wrote target.pdf" in first
                  and not view.get_status("pdfpane_saveas"))
        else:
            ok = (V.for_view(view).index_state in ("absent", "building",
                                                   "complete")
                  and annots(target) == marks + 1)
        check("row 223 %s: C-4/C-5/C-6/C-11's outcome and its line" % case,
              ok, "copies=%d name=%s unwritten=%d marks %d -> %d/%d "
              "status=%r said=%r" % (
                  len(copies), os.path.basename(view.file_name() or ""),
                  unwritten(view), marks, annots(path), annots(target),
                  status[:80], said[-2:]))


@row(224, ORDERS)
def _(route, order):
    # (C) commit 4, C-7: a reload in a Save As's gap (UNREAL: the post
    # withheld past it) -- onto (a) a different file, (b) one of unknown
    # identity (9p), (c) the PDF under a hard link ("same"). The dying
    # generation keeps the finished copy in TEMP and writes
    # [process, generation, copy, target] on every view of the buffer, the
    # mark staying three items; the new generation's S-6 line is the one
    # true line, naming the PDF's own path for "same"; the late post keeps
    # the copy and the note. (d) A clone made after the reload carries the
    # note when the original closes on it (_HANDED). (e) A note of another
    # generation than the mark's is not read: the restart advice. Reverts:
    # no note at the unload ((a)-(c)); the target's spelling for "same"
    # ((c)); the note not handed ((d)); read without the generation's match
    # ((e)).
    for case in ("(a) different", "(b) unknown", "(c) same"):
        reset()
        path = copy_of("c7 %s.pdf" % case[:3], SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        marks = annots(path)
        target = os.path.join(folder(), "target.pdf")
        if case.endswith("same"):
            os.link(path, target)
        elif case.endswith("unknown"):
            with open(target, "wb") as fh:
                fh.write(b"his other file\n")
            NINEP.update((target, path))
        token, generation = V.process_token(), V.sublime.GENERATION
        save_as(view, target,
                act=lambda v: menu_save(v, withhold_post=True))
        copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
                  if n.startswith("pdfpane-saveas-")]
        reloaded(224, route, order)
        named = path if case.endswith("same") else target
        note = view.settings().get("pdf_pane_saveas_copy")
        resting = view.settings().get("pdf_pane_save_open")
        line = view.get_status("pdfpane_err")
        hook(view, "on_post_save")          # the late post, a stuck one's
        run_for(500)
        ok = (len(copies) == 1 and note == [token, generation, copies[0],
                                            named]
              and type(resting) is list and len(resting) == 3
              and line == "PdfPane: a Save As of %s was interrupted; your "
              "annotated PDF is in %s. Close this tab without saving, copy "
              "that file over %s, then reopen it" % (
                  os.path.basename(path), copies[0], named)
              and os.path.exists(copies[0])
              and annots(copies[0]) == marks + 1
              and view.settings().get("pdf_pane_saveas_copy") == note)
        check("row 224 %s: a reload in a Save As's gap (%s, the %s order): "
              "the copy kept, the note beside the mark, S-6's one true line"
              % (case, route, order), ok,
              "copies=%d note=%r mark=%r line=%r" % (
                  len(copies), note, resting, line))
        if case.startswith("(a)"):
            heir = clone(view)
            close(view, answer="nein")
            run_for(500)
            check("row 224 (d) a clone made after the reload carries the note "
                  "when the original closes on it (%s, the %s order)"
                  % (route, order),
                  heir.settings().get("pdf_pane_saveas_copy") == note,
                  "heir=%r" % heir.settings().get("pdf_pane_saveas_copy"))
            heir.settings().set("pdf_pane_saveas_copy",
                                [token, "an older generation", copies[0],
                                 named])
            again = V.say_stuck(heir)
            check("row 224 (e) a note of another generation than the mark's "
                  "is not read: the restart advice (%s, the %s order)"
                  % (route, order),
                  "was being saved when PdfPane reloaded" in again
                  and copies[0] not in again, repr(again))
        NINEP.clear()
        V.SAVES.clear()
        for other in WIN.views_:
            other.valid = False         # a stuck tab rests at REFUSAL (X-Y2')


@row(225)
def _():
    # The (C) review's rv 9001, adopted (F-A, C-6/N5): a Save As whose
    # copy-over failed (a writer at the post) keeps and names its copy on
    # the tab's key; the next plain save replaces the key, but while the
    # copy file is there the key still points to it -- and once the file
    # is gone, the next save's finish drops the pointer. (b) A clone heir
    # carries it. Reverts: the key erased at every finish (the pointer lost
    # with the copy still there); the pointer not handed ((b)).
    reset()
    path = copy_of("c6 n5.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "target.pdf")
    with open(target, "wb") as fh:
        fh.write(b"his old file\n")
    AFTER_WRITE.append(lambda at: at == target and another_program(
        target, writes=True))
    try:
        save_as(view, target)
    finally:
        release_others()
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    first = view.get_status("pdfpane_saveas")
    check("row 225 (rv 9001): after the failed copy-over the key names the "
          "kept copy", len(copies) == 1 and copies[0] in first,
          (copies, first[:200]))
    menu_save(view)
    run_for(2500)
    after = view.get_status("pdfpane_saveas") or ""
    check("row 225 (rv 9001): after the next plain save the copy is still "
          "there, and the key still points to it (N5)",
          len(copies) == 1 and os.path.exists(copies[0])
          # Since batch 3 (c) Option S the line also says the last Save As
          # did not write its target; the pointer to the copy ends it.
          and after.startswith("PdfPane: the last Save As did not write "
                               "target.pdf")
          and after.endswith("your annotated PDF from it is still kept in %s"
                             % copies[0]), after[:200])
    # (b) A clone made now takes the pointer when the original closes on it
    # (_HANDED, the review's call 4), and its next save keeps pointing.
    heir = clone(view)
    close(view, answer="nein")
    run_for(500)
    menu_save(heir)
    run_for(2500)
    carried = heir.get_status("pdfpane_saveas") or ""
    check("row 225 (b): a clone heir carries the pointer, and its next save "
          "still names the kept copy",
          heir.settings().get("pdf_pane_saveas_kept") == copies[0]
          and copies[0] in carried, (
              heir.settings().get("pdf_pane_saveas_kept"), carried[:200]))
    os.unlink(copies[0])
    menu_save(heir)
    run_for(2500)
    gone = heir.get_status("pdfpane_saveas") or ""
    check("row 225: once the copy is gone, the next save drops the pointer",
          gone == "", gone[:200])


@row(226)
def _():
    # The (C) review's rv 9002, adopted (F-B): a Save As onto the PDF
    # itself (a hard link, "same") whose copy-over fails (a writer at the
    # post): the PDF holds Sublime's page lines and the copy is the only
    # good PDF. The line, read from what the PDF holds (page lines), is
    # C-7's, naming the PDF's own path, never the alias alone; the copy
    # kept; no line says the PDF is unchanged; the tab reads dirty over its
    # pending mark (K0 with no read-back: RS-C4); the next plain save keeps
    # the copy and the key's pointer to it. Reverts: the alias-only line
    # ("alias.pdf is not a PDF"); the read-back issued over page lines (the
    # tab clean over its mark).
    reset()
    path = copy_of("same fail.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "alias.pdf")
    os.link(path, target)
    AFTER_WRITE.append(lambda at: at == target and another_program(
        target, writes=True))
    try:
        said = save_as(view, target)
    finally:
        release_others()
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    check("row 226 (rv 9002): the copy kept, and C-7's line names the "
          "PDF's own path", len(copies) == 1 and any(
              "same fail.pdf holds the tab's page lines; your annotated "
              "PDF is in %s. Close this tab without saving, copy that file "
              "over %s, then reopen it"
              % (copies[0], path) in m for m in said)
          and not is_pdf_any(path), said[-2:])
    check("row 226 (RS-C4): the tab reads dirty over its pending mark",
          unwritten(view) == 1 and view.is_dirty(),
          "unwritten=%d dirty=%s" % (unwritten(view), view.is_dirty()))
    check("row 226 (rv 9002): no line says the PDF is unchanged, none names "
          "the alias alone", not any("is unchanged" in m or "alias.pdf is "
                                     "not a PDF" in m for m in said),
          said[-2:])
    menu_save(view)
    run_for(2500)
    after = view.get_status("pdfpane_saveas") or ""
    check("row 226 (rv 9002): after the next save the copy is still there, "
          "and the key points to it", len(copies) == 1
          and os.path.exists(copies[0]) and copies[0] in after, after[:200])
    # (b) Through _save_as_left: another program's bytes after Sublime's
    # page lines on the hard link -- not what the Save As wrote, so no
    # overwrite step (F-C): the true description, the PDF named, and the
    # pointer to the copy.
    reset()
    path = copy_of("same other.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "alias.pdf")
    os.link(path, target)
    AFTER_WRITE.append(lambda at: at == target and (
        open(at, "ab").write(b"their own bytes, appended")))
    said = save_as(view, target)
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    check("row 226 (b) something else on the PDF itself: what it holds, "
          "the PDF named, the pointer, no overwrite step (F-C)",
          len(copies) == 1 and any(
              "same other.pdf holds something else; your annotated PDF from "
              "this Save As is in %s" % copies[0]
              in m for m in said)
          and not any("copy that file over" in m for m in said), said[-2:])


@row(227)
def _():
    # The narrow review's rv 9003, adopted (F-C): a Save As onto the PDF
    # under a hard link ("same"); inside its gap another program writes a
    # NEW, valid version of the PDF in place (a build). At the post the
    # target holds neither page lines nor the copy: the line describes it
    # truly and points to the copy, and never says the PDF holds what the
    # Save As left, nor tells him to copy the older PDF over the newer one;
    # the newer build is left. Revert: C-7's line in _save_as_left.
    reset()
    path = copy_of("same newer.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "alias.pdf")
    os.link(path, target)
    newer = open(FIXTURE, "rb").read()

    def build(at):
        if at == target:
            with open(target, "r+b") as fh:
                fh.write(newer)
                fh.truncate()
    AFTER_WRITE.append(build)
    try:
        said = save_as(view, target)
    finally:
        release_others()
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    check("row 227 (rv 9003): a newer build in the gap: left, said truly, "
          "the copy pointed to, no overwrite step",
          read(path) == newer and len(copies) == 1
          and any("same newer.pdf holds a PDF that PdfPane did not write; "
                  "your annotated PDF from this Save As is in %s"
                  % copies[0] in m for m in said)
          and not any("holds what the Save As left" in m
                      or "copy that file over" in m for m in said),
          said[-2:])


@row(228)
def _():
    # The (C) gates' RS-C6 and RS-C3, in the model: a Save As onto the PDF
    # under a hard link ("same") whose target holds, at the post, (a) the
    # PDF untouched -- the PDF read-only, Sublime's write refused (its W
    # box, cancelled); (b) 0 B -- another program's truncate at the post
    # (latexmk's). The line says what the PDF holds now, read: "still holds
    # a PDF -- PdfPane did not write it", "is empty -- PdfPane left it as it
    # is"; the copy pointed to; no advice to copy it over the PDF. (c) A
    # copy-over that stopped part way: "part of PdfPane's copy", and the
    # advice to copy it over (the untouched PDF of (a) is a prefix of the
    # copy too -- an incremental update -- and is not taken for this).
    # Revert: the line chosen by identity alone (the page-lines line, its
    # advice).
    for case in ("(a) read-only, untouched", "(b) 0 B at the post",
                 "(c) part way"):
        reset()
        path = copy_of("c6 %s.pdf" % case[:3], SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        before = read(path)
        target = os.path.join(folder(), "alias.pdf")
        os.link(path, target)
        undo = []
        if case.startswith("(a)"):
            os.chmod(path, 0o444)
        elif case.startswith("(b)"):
            AFTER_WRITE.append(lambda at, target=target: at == target and (
                open(target, "r+b").truncate(0)))
        else:
            undo.append(copy_over_fails("part way"))
        try:
            said = save_as(view, target)
        finally:
            os.chmod(path, 0o644)
            for done in undo:
                done()
        run_for(500)
        copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
                  if n.startswith("pdfpane-saveas-")]
        if case.startswith("(c)"):
            check("row 228 (c) part way: \"part of PdfPane's copy\", the "
                  "advice to copy it over", len(copies) == 1 and any(
                      "%s holds part of PdfPane's copy, not a whole PDF; "
                      "your annotated PDF is in %s. Close this tab without "
                      "saving, copy that file over %s, then reopen it" % (
                          os.path.basename(path), copies[0], path) in m
                      for m in said), said[-2:])
            continue
        words = ("still holds your PDF -- PdfPane did not write it"
                 if case.startswith("(a)") else "is empty")
        check("row 228 %s: the line says what the PDF holds, the copy "
              "pointed to, no overwrite advice" % case,
              len(copies) == 1
              and (read(path) == before if case.startswith("(a)")
                   else read(path) == b"")
              and any("%s %s; your annotated PDF from this Save As is in %s"
                      % (os.path.basename(path), words, copies[0]) in m
                      for m in said)
              and not any("copy that file over" in m for m in said),
              said[-2:])


@row(229)
def _():
    # The narrow review's rv 9004 and holds_demo, adopted (F-D, F-E; his
    # rule: a message never infers one file's state from the other's).
    # (a) A Save As onto a DIFFERENT file of unknown identity (9p, as every
    # \\wsl.localhost file) whose copy-over fails at the open: the target
    # holds the page lines, the PDF is intact. Both are read by their own
    # paths and named with what each holds; no advice to copy over the
    # intact PDF; the read-back runs (no "changed on disk" box, row 140).
    # (b) A PDF of two revisions (a saved mark), a Save As onto it under a
    # hard link, the copy-over cut 300 bytes past the PDF's own end -- just
    # past a %%EOF: "part of PdfPane's copy", and the advice. Reverts: the
    # target-only read ((a)); the %%EOF test before the prefix test ((b)).
    reset()
    path = copy_of("unk diff.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    before = read(path)
    target = os.path.join(folder(), "his choice.pdf")
    shutil.copyfile(SMALL, target)              # an existing file he named
    NINEP.update((target, path))
    undo = copy_over_fails("at the open")
    try:
        said = save_as(view, target)
    finally:
        undo()
        NINEP.clear()
        release_others()
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    check("row 229 (a) (rv 9004) an unknown different target: each file "
          "named with what it holds, no advice over the intact PDF",
          read(path) == before and len(copies) == 1 and any(
              "his choice.pdf holds the tab's page lines; unk diff.pdf still "
              "holds your PDF -- PdfPane did not write it; your annotated PDF "
              "from this Save As is in %s" % copies[0] in m for m in said)
          and not any("copy that file over" in m for m in said), said[-2:])
    reset()
    path = copy_of("two revisions.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    menu_save(view)                     # the PDF's second revision
    run_for(2500)
    viewer = V.for_view(view)
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))
    size = len(read(path))
    target = os.path.join(folder(), "alias.pdf")
    os.link(path, target)
    undo = copy_over_fails(size + 300)
    try:
        said = save_as(view, target)
    finally:
        undo()
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    check("row 229 (b) two revisions, the copy-over cut 300 B past the PDF's "
          "end: \"part of PdfPane's copy\", the advice",
          annots(path) >= 1 and len(read(path)) == size + 300
          and len(copies) == 1 and any(
              "two revisions.pdf holds part of PdfPane's copy, not a whole "
              "PDF; your annotated PDF is in %s. Close this tab without "
              "saving, copy that file over %s, then reopen it"
              % (copies[0], path) in m for m in said), said[-2:])


@row(230)
def _():
    # The rig's final re-check, folded in. (a) RS-C2's 9p arm: a Save As
    # onto the PDF's \\wsl.localhost spelling, whose stat and read raise
    # (identity "unknown"), Sublime's write not landing: the PDF, read by
    # its own path, is an untouched PDF, and the line says so -- never
    # "may hold the buffer behind the tab's pages" -- with no advice to copy
    # over it. (b) Two spellings with one leaf (\\wsl$ and \\wsl.localhost
    # in the rig; a symlink of the same name here, 9p "unknown"), both 0 B
    # at the post: "is empty" said once. Reverts: the unreadable branch's
    # old line ((a)); both clauses said ((b)).
    reset()
    path = copy_of("c2 9p.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    before = read(path)
    target = os.path.join(folder(), "alias 9p.pdf")
    os.symlink(path, target)
    UNSTATTABLE.add(target)
    AFTER_WRITE.append(lambda at, path=path, before=before: at == target and (
        open(path, "wb").write(before)))          # the 9p write never lands

    def denied(target_, text, real=_only_page_lines, **kwargs):
        if target_ == target:
            raise PermissionError(13, "Permission denied (the probe)",
                                  target_)
        return real(target_, text, **kwargs)
    savenet.only_page_lines = denied
    try:
        said = save_as(view, target)
    finally:
        savenet.only_page_lines = _only_page_lines
        UNSTATTABLE.clear()
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    check("row 230 (a) an unreadable target, an untouched PDF: the PDF read "
          "by its own path and said untouched, no advice",
          read(path) == before and len(copies) == 1 and any(
              "alias 9p.pdf could not be read; c2 9p.pdf still holds your "
              "PDF -- PdfPane did not write it; your annotated PDF from this "
              "Save As is in %s" % copies[0] in m for m in said)
          and not any("may hold the buffer" in m or "copy that file over"
                      in m for m in said), said[-2:])
    reset()
    path = copy_of("one leaf.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "one leaf.pdf")
    os.symlink(path, target)
    NINEP.update((target, path))
    AFTER_WRITE.append(lambda at: at == target and (
        open(target, "r+b").truncate(0)))
    try:
        said = save_as(view, target)
    finally:
        NINEP.clear()
    run_for(500)
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    check("row 230 (b) two spellings, one leaf, both empty: said once",
          len(copies) == 1 and any(
              "PdfPane: one leaf.pdf is empty; your annotated PDF from this "
              "Save As is in %s" % copies[0] in m for m in said), said[-2:])


@row(231)
def _():
    # pwfocus C2 (E, #3, A1-7): the locked state is written at its
    # evidence, and taken away at its evidence. (a) A declined prompt whose
    # PDF was deleted meanwhile: the cancel reads the path and says "not
    # there right now", the tab not locked any more; when the file is back,
    # Q-ACT reopens it at his next look, and it is asked again. (b) A locked
    # tab whose next load fails for another reason: _kept's other branch
    # drops the lock. (c) A locked tab whose PDF is gone at a Reload:
    # attach's missing branch drops it. (d) RF-LIN: a linearized PDF opened
    # and declined keeps its new tab. Reverts: the cancel's stat ((a): the
    # locked line over a missing file); _kept's discard ((b)); the missing
    # branch's discard ((a), (c)); master's closing cancel ((d), row 48).
    reset()
    path = encrypted("c2 declined gone.pdf")
    data = read(path)
    view = restored(path, 0, clean=True)
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    os.remove(path)
    PANELS.cancel()
    sublime.drain()
    gone = err(view)
    check("row 231 (a) declined over a deleted PDF: \"not there right now\", "
          "not locked, the tab kept",
          is_kept(view) and view.id() not in V._locked
          and gone == "PdfPane: c2 declined gone.pdf is not there right now "
          "-- PdfPane: Reload when it is back", repr(gone))
    with open(path, "wb") as fh:
        fh.write(data)
    asked, attempts = len(PANELS.shown), STARTS.count(view.id())
    activate(view)
    wait_for(lambda: view.id() in V._locked, 20)
    answered()
    # pwfocus C4 (his QF2): he declined this tab's prompt, and nothing since
    # was another tab, Reload or Open -- locked again, not asked.
    check("row 231 (a) the file back, his next look: Q-ACT reopens it, "
          "locked again, not asked (declined, QF2)",
          STARTS.count(view.id()) > attempts
          and len(PANELS.shown) == asked and view.id() in V._locked,
          "runs %d -> %d prompts %d -> %d" % (
              attempts, STARTS.count(view.id()), asked, len(PANELS.shown)))
    reload_tab(view)
    wait_for(lambda: len(PANELS.shown) > asked, 20)
    check("row 231 (a) and Reload asks", len(PANELS.shown) == asked + 1,
          repr(PANELS.shown))
    PANELS.cancel()
    sublime.drain()
    reset()
    path = encrypted("c2 other failure.pdf")
    view = restored(path, 0, clean=True)
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    PANELS.cancel()
    sublime.drain()
    locked = view.id() in V._locked
    shutil.copyfile(FIXTURE, path)          # a plain PDF now, but its load
    BACKEND.geometry_fails = True           # fails for another reason
    try:
        before = STARTS.count(view.id())
        reload_tab(view)
        tried_once_more(view, before)
    finally:
        BACKEND.geometry_fails = False
    check("row 231 (b) a locked tab's load fails for another reason: not "
          "locked any more, \"could not open\"", locked and is_kept(view)
          and view.id() not in V._locked
          and err(view).startswith("PdfPane: could not open c2 other "
                                   "failure.pdf"), repr(err(view)))
    reset()
    path = encrypted("c2 missing at reload.pdf")
    view = restored(path, 0, clean=True)
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    PANELS.cancel()
    sublime.drain()
    locked = view.id() in V._locked
    os.remove(path)
    reload_tab(view)
    wait_for(lambda: "is not there right now" in err(view), 20)
    check("row 231 (c) a locked tab's PDF gone at a Reload: not locked any "
          "more, \"not there right now\"", locked and is_kept(view)
          and view.id() not in V._locked and "is not there right now"
          in err(view), repr(err(view)))
    # (d) RF-LIN's shape (his QF1 includes it): a linearized encrypted PDF
    # opened by PdfPane: Open -- the tail test misses it, so a tab is made
    # and asked in place; Escape keeps that new tab (master closed it).
    reset()
    path = encrypted("c2 linearized open.pdf", linearized=True)
    P.open_at(WIN, path)
    wait_for(lambda: PANELS.shown, 20)
    view = WIN.find_open_file(path)
    PANELS.cancel()
    sublime.drain()
    check("row 231 (d) RF-LIN: a linearized PDF opened, asked in place, "
          "Escape: the new tab stays, locked, its line",
          view is not None and is_kept(view) and view.id() in V._locked
          and err(view) == "PdfPane: c2 linearized open.pdf needs a password "
          "-- PdfPane: Reload asks for it",
          "view=%s err=%r" % (view and view.valid, view and err(view)))


@contextlib.contextmanager
def held_probes():
    """pwfocus's probe threads held: each work() is collected, to be run
    when a row says (the probe's verdict then comes back through the UI
    queue, as it would)."""
    works = []
    real = P.threading
    P.threading = types.SimpleNamespace(
        Thread=lambda target, daemon=True: types.SimpleNamespace(
            start=lambda: works.append(target)))
    try:
        yield works
    finally:
        P.threading = real


def run_probe(work):
    """A held probe, run now, its verdict delivered."""
    work()
    sublime.drain()


@row(232)
def _():
    # pwfocus C3: only the tab in front is asked; the ask's identity; every
    # result branch empties; E's guards. (a) A restart with two locked
    # tabs: only the one in front is asked. (b) The gate: another input
    # panel up -- nothing of ours shown, the slot empty. (c) Each verdict
    # empties what its ask holds: the password opens (slot and check
    # empty); another failure (nothing left). (d) The tab closed while its
    # probe runs: nothing written. (e) The PDF deleted before its probe:
    # "not there right now", nothing left. (f) A raise in the verdict's
    # attach: the slot still emptied. (g) A closed window's slot dropped at
    # the next decision. (h) A withdrawn ask's verdict writes nothing. (i)
    # Two tabs' probes, the withdrawn tab's (the older) last: it writes
    # nothing, no second prompt -- the same-tab case is row 908. (j) A "needs a password" verdict after the tab loaded
    # by another route: nothing written. (k) The show only in the slot's
    # window. Reverts: every locked tab asked ((a)); no gate ((b)); no
    # finally ((c), (f)); no liveness guard ((d)); no dead-window drop
    # ((g)); no identity check ((h), (i)); no E guard ((j)); no window check
    # ((k)).
    def clean():
        return not P._SLOT and not P._CHECKING

    # (a)
    reset()
    back_path = encrypted("c3 behind.pdf")
    front_path = encrypted("c3 front.pdf")
    front = restored(front_path, 0, clean=True)
    behind = restored(back_path, 0, clean=True)     # the last to load
    WIN.active = front                              # but not in front
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    answered()
    check("row 232 (a) a restart, two locked tabs: only the one in front is "
          "asked", PANELS.shown == ["Password for c3 front.pdf:"]
          and behind.id() in V._locked and front.id() in V._locked
          and err(behind) == "PdfPane: c3 behind.pdf needs a password -- "
          "PdfPane: Reload asks for it", repr(PANELS.shown))
    PANELS.answer(PASSWORD)
    wait_for(lambda: loaded(front), 20)
    check("row 232 (c) the password opens it: nothing of the ask is left",
          loaded(front) and clean(), repr((P._SLOT, P._CHECKING)))
    # (b)
    reset()
    path = encrypted("c3 gate.pdf")
    view = restored(path, 0, clean=True)
    PANELS.show("Go to page (1-9):", lambda text: None, None)   # not ours
    rebuilt()
    wait_for(lambda: P._SLOT, 5)
    wait_for(lambda: not P._SLOT, 20)                # its verdict came back
    check("row 232 (b) the gate: another input panel up, nothing of ours "
          "shown, the slot empty, the line said",
          PANELS.shown == ["Go to page (1-9):"] and clean()
          and view.id() in V._locked and "needs a password" in err(view),
          repr(PANELS.shown))
    PANELS.cancel()
    # (c) another failure
    reset()
    path = encrypted("c3 other.pdf")
    view = restored(path, 0, clean=True)
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        BACKEND.geometry_fails = True
        try:
            run_probe(works[0])
            tried_once_more(view, STARTS.count(view.id()) - 1)
        finally:
            BACKEND.geometry_fails = False
    check("row 232 (c) another failure: nothing of the ask left, no prompt",
          clean() and not PANELS.shown and is_kept(view), repr(PANELS.shown))
    # (d)
    reset()
    path = encrypted("c3 closed.pdf")
    view = restored(path, 0, clean=True)
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        V._locked.discard(view.id())
        view.set_status("pdfpane_err", "")
        view.valid = False
        WIN.views_.remove(view)
        run_probe(works[0])
    check("row 232 (d) the tab closed while its probe ran: nothing written",
          clean() and view.id() not in V._locked and not err(view)
          and not PANELS.shown, repr((err(view), PANELS.shown)))
    # (e)
    reset()
    path = encrypted("c3 deleted.pdf")
    view = restored(path, 0, clean=True)
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        os.remove(path)
        run_probe(works[0])
    run_for(500)
    check("row 232 (e) the PDF deleted before its probe: \"not there right "
          "now\", not locked, nothing left", clean() and not PANELS.shown
          and view.id() not in V._locked and "is not there right now"
          in err(view), repr(err(view)))
    # (f)
    reset()
    path = encrypted("c3 raise.pdf")
    view = restored(path, 0, clean=True)
    real_attach = V.attach
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        BACKEND.geometry_fails = True

        def raising(*args, **kwargs):
            raise RuntimeError("planted (the probe): in the verdict's attach")
        V.attach = raising
        try:
            run_probe(works[0])
        except RuntimeError:
            pass
        finally:
            V.attach = real_attach
            BACKEND.geometry_fails = False
    del RAISED[:]
    check("row 232 (f) a raise in the verdict's attach: the slot emptied",
          clean(), repr(P._SLOT))
    # (g)
    reset()
    path = encrypted("c3 window.pdf")
    view = restored(path, 0, clean=True)
    other = Win()
    P._SLOT[other.id()] = P._Ask(other, view, path)
    sublime._windows.remove(other)
    P._front(WIN)
    check("row 232 (g) a closed window's slot dropped at the next decision",
          other.id() not in P._SLOT, repr(P._SLOT))
    PANELS.cancel()
    # (h) and (i)
    reset()
    one = encrypted("c3 one.pdf")
    two = encrypted("c3 two.pdf")
    first = restored(one, 0, clean=True)
    second = restored(two, 0, clean=True)
    with held_probes() as works:
        WIN.active = first
        rebuilt()
        wait_for(lambda: works, 20)
        old = works[-1]                         # first's probe
        WIN.active = second
        P._front(WIN, activation=True)          # first withdrawn; second asked
        wait_for(lambda: len(works) >= 2, 20)
        V._locked.discard(first.id())
        first.set_status("pdfpane_err", "")
        run_probe(old)
        check("row 232 (h) a withdrawn ask's verdict writes nothing",
              first.id() not in V._locked and not err(first)
              and not PANELS.shown, repr((err(first), PANELS.shown)))
        V.say_locked(first, one)
        WIN.active = first
        P._front(WIN, activation=True)          # first asked again
        wait_for(lambda: len(works) >= 3, 20)
        newer = works[-1]
        stale = works[-2]                       # second's, withdrawn
        run_probe(newer)
        shown = list(PANELS.shown)
        V._locked.discard(second.id())
        second.set_status("pdfpane_err", "")
        run_probe(stale)
    check("row 232 (i) two tabs' probes, the withdrawn tab's older one "
          "last: one prompt, and it writes nothing (the same-tab case: row "
          "908)", shown == ["Password for c3 one.pdf:"]
          and PANELS.shown == shown and second.id() not in V._locked
          and not err(second), repr((shown, PANELS.shown, err(second))))
    PANELS.cancel()
    # (j)
    reset()
    path = encrypted("c3 loaded meanwhile.pdf")
    view = restored(path, 0, clean=True)
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        V.attach(view, PASSWORD, unlockable=False)
        wait_for(lambda: loaded(view), 20)
        V._locked.discard(view.id())
        run_probe(works[0])
    check("row 232 (j) a \"needs\" verdict after the tab loaded another way: "
          "nothing written, no prompt", loaded(view) and clean()
          and view.id() not in V._locked and not PANELS.shown,
          repr(PANELS.shown))
    # (k)
    reset()
    path = encrypted("c3 moved.pdf")
    view = restored(path, 0, clean=True)
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        other = Win()
        view.win = other                        # dragged to another window
        run_probe(works[0])
    check("row 232 (k) the show only in the slot's window: none after a move",
          not PANELS.shown and clean(), repr(PANELS.shown))


class FakeWidget:
    """A widget of a window (sheet_id() == 0): the input panel's view, the
    find field, an overlay's input, the console. Its activation and its
    deactivation are a row's to fire."""
    _next = [90000]

    def __init__(self, win, element):
        FakeWidget._next[0] += 1
        self.vid = FakeWidget._next[0]
        self.win = win
        self.el = element
        self._s = ViewSettings()
        self._s["is_widget"] = True

    def id(self): return self.vid
    def window(self): return self.win
    def sheet_id(self): return 0
    def sheet(self): return None
    def is_loading(self): return False
    def element(self): return self.el
    def settings(self): return self._s
    def is_valid(self): return True
    def file_name(self): return None
    def buffer(self): return types.SimpleNamespace(views=lambda: [self])
    def buffer_id(self): return self.vid
    def is_read_only(self): return False
    def size(self): return 0
    def substr(self, region): return ""
    def sel(self): return []
    def get_status(self, key): return ""


def locked_front(name, marks=0):
    """A restored locked tab, in front, its prompt up (C3's T2)."""
    path = encrypted(name)
    view = restored(path, marks, clean=not marks)
    WIN.active = view
    rebuilt()
    wait_for(lambda: PANELS.up is not None, 20)
    return path, view


def ticks():
    """The delay-0 hand-offs (T1's and T4's ticks), and a probe's verdict."""
    sublime.drain()
    run_for(300)


def said(words):
    return any(words in m for m in STATUS)


def answered():
    """Real time, for a "no prompt" check on an unheld probe (round 2, R2-1):
    ticks() and run_for() only move the model's clock, so a probe thread may
    still be running when they return. The ticks, then every ask under way
    in any window has had its answer delivered."""
    ticks()
    # A timeout fails: a stalled probe must not read as "no prompt" (R3-2).
    if not wait_for(lambda: not P._CHECKING and not any(
            ask.state == "probing" for ask in P._SLOT.values()), 20):
        check("answered(): every ask under way had its answer within 20 s",
              False, repr(([(a.view.id(), a.state)
                            for a in P._SLOT.values()], list(P._CHECKING))))
    ticks()


@row(233)
def _():
    # pwfocus C4: activation (T1), the one focus record (F, findui's),
    # T3/T4 and H's lines -- each arm as the design's C4 list names it.
    INPUT = FakeWidget(WIN, "input:input")          # our input panel's view
    FIND = FakeWidget(WIN, "find:input")
    PALETTE = FakeWidget(WIN, "command_palette:input")
    GOTO = FakeWidget(WIN, "goto_anything:input")

    # P1 b, Escape: the widget deactivates, the tab is activated, then the
    # cancel -- declined; the tick asks nothing.
    reset()
    path, e1 = locked_front("c4 escape.pdf")
    L.on_activated(INPUT)
    L.on_deactivated(INPUT)
    activate(e1)
    PANELS.cancel()
    answered()
    check("row 233 P1 b: Escape -- declined, not asked again by the tick",
          len(PANELS.shown) == 1 and P._declined == e1.id()
          and "needs a password" in err(e1), repr(PANELS.shown))

    # RF-EN, Enter: deactivation, activation (its tick joins), then on_done.
    reset()
    path, e1 = locked_front("c4 enter.pdf")
    L.on_activated(INPUT)
    L.on_deactivated(INPUT)
    activate(e1)
    PANELS.answer(PASSWORD)
    wait_for(lambda: loaded(e1), 20)
    check("row 233 RF-EN: Enter -- the tick joins; one prompt, it opens",
          len(PANELS.shown) == 1 and loaded(e1), repr(PANELS.shown))

    # #1, the palette's order (its widget deactivates, T1, the command) with
    # find up: one ask, his explicit one; the refusal says so.
    reset()
    path, e1 = locked_front("c4 palette.pdf")
    PANELS.cancel()                         # declined, then he leaves it
    P._declined = None
    WIN.other_panel = "find"
    L.on_activated(PALETTE)
    del STATUS[:]
    L.on_deactivated(PALETTE)
    WIN.active = e1
    L.on_activated(e1)                      # T1: its tick is queued, not run
    reload_tab(e1)                          # T3 synchronously, then the ticks
    wait_for(lambda: said("close the panel"), 20)
    check("row 233 #1: the palette's Reload with find up -- one ask, his: "
          "\"close the panel, then PdfPane: Reload\"",
          len(PANELS.shown) == 1 and said(
              "PdfPane: c4 palette.pdf needs a password -- close the panel, "
              "then PdfPane: Reload"), repr(STATUS))

    # #4 a: "checking X" only once its probe has started -- not while it
    # waits for discovery (#4 c: and then it asks; no "no renderer").
    reset()
    path, e1 = locked_front("c4 discovery.pdf")
    PANELS.cancel()                         # declined
    saved = V._backend, V._backend_error, V._discovery_started
    V._backend, V._backend_error, V._discovery_started = None, None, True
    del STATUS[:]
    with held_probes() as works:
        try:
            reload_tab(e1)
            ticks()
            early = said("checking c4 discovery.pdf")
            V._discovered(saved[0], None)
            ticks()
            started = len(works)
            late = said("checking c4 discovery.pdf")
        finally:
            V._backend, V._backend_error, V._discovery_started = saved
        if works:
            run_probe(works[0])
    ticks()
    check("row 233 #4 a: \"checking X\" only once the probe started",
          not early and started == 1 and late, repr((early, started, late)))
    check("row 233 #4 c: Reload during discovery -- it waits, then asks; no "
          "\"no renderer\"", len(PANELS.shown) == 2
          and not said("no renderer"), repr(PANELS.shown))

    # #4 b (i): our own prompt focused, then his explicit act: "open below",
    # no second prompt. (ii) Find focused, then Reload: a probe, then the
    # refusal line.
    reset()
    path, e1 = locked_front("c4 open below.pdf")
    L.on_activated(INPUT)
    del STATUS[:]
    P._explicit(e1)
    answered()
    check("row 233 #4 b (i): our prompt focused, then his act -- \"open "
          "below\", no second prompt", len(PANELS.shown) == 1 and said(
              "PdfPane: c4 open below.pdf's password prompt is open below"),
          repr(STATUS))
    PANELS.cancel()
    L.on_deactivated(INPUT)
    activate(e1)
    ticks()
    L.on_activated(FIND)
    WIN.other_panel = "find"
    del STATUS[:]
    with held_probes() as works:
        reload_tab(e1)
        ticks()
        probed = len(works)
        if works:
            run_probe(works[0])
    ticks()
    check("row 233 #4 b (ii): find focused, then Reload -- a probe, then "
          "the refusal line", probed == 1 and len(PANELS.shown) == 1
          and said("needs a password -- close the panel, then PdfPane: "
                   "Reload"), repr((probed, STATUS)))

    # #5 / RF-TR (a): a side-bar preview (semi-transient) in its measured
    # order, our prompt up for e1: withdrawn, another view's decline
    # cleared, the record clear.
    reset()
    path, e1 = locked_front("c4 preview.pdf")
    L.on_activated(INPUT)
    P._declined = 424242                    # another view's decline
    L.on_deactivated(INPUT)
    activate(e1)
    L.on_deactivated(e1)
    u1 = View(Buf(os.path.join(folder(), "u1.txt"), "text\n"), WIN)
    u1.semi = True
    activate(u1)
    ticks()
    check("row 233 #5 RF-TR (a): a side-bar preview -- the prompt withdrawn, "
          "the decline cleared, the record clear",
          PANELS.up is None and P._declined is None
          and P.findui.focused_widget(WIN) is None and not P._SLOT,
          repr((PANELS.up and PANELS.up[0], P._declined, P._SLOT)))

    # #5 / RF-TR (b): a transient sheet's activation under an open Goto
    # Anything: the record unchanged, nothing withdrawn, the decline kept.
    reset()
    path, e1 = locked_front("c4 transient.pdf")
    L.on_activated(GOTO)
    P._declined = 424242
    t1 = View(Buf(os.path.join(folder(), "t1.txt"), "text\n"), WIN)
    t1.transient = True
    activate(t1)
    ticks()
    check("row 233 #5 RF-TR (b): a transient sheet's activation -- the "
          "record unchanged, nothing withdrawn, the decline kept",
          P.findui.focused_widget(WIN) == GOTO.id() and PANELS.up is not None
          and P._declined == 424242,
          repr((P.findui.focused_widget(WIN), PANELS.up, P._declined)))

    # The withdraw on T1's tick only: RF-FL's shape -- the record empty (a
    # background window's widget deactivated), a previewed sheet in front
    # with no event -- then a T4 tick: nothing withdrawn.
    reset()
    path, e1 = locked_front("c4 t4 only.pdf")
    other = View(Buf(os.path.join(folder(), "o.txt"), "text\n"), WIN)
    WIN.active = e1
    WIN.active = other                      # no event: a preview's move
    L.on_post_window_command(WIN, "hide_panel", {})
    ticks()
    check("row 233 the withdraw only on an activation: a T4 tick with "
          "another sheet in front withdraws nothing",
          PANELS.up is not None and P._SLOT, repr(PANELS.up))

    # #6: a widget's deactivation missed, then a tab activated: the record
    # clear, the ask runs. And a deactivation clears by id across windows.
    reset()
    path = encrypted("c4 missed.pdf")
    e1 = restored(path, 0, clean=True)
    WIN.active = e1
    L.on_activated(PALETTE)                 # its deactivation never comes
    rebuilt()
    wait_for(lambda: e1.id() in V._locked, 20)
    answered()
    stopped = not PANELS.shown
    activate(e1)
    wait_for(lambda: PANELS.shown, 20)
    check("row 233 #6: a missed deactivation, then a tab activated -- the "
          "record clear, asked", stopped and PANELS.shown == [
              "Password for c4 missed.pdf:"], repr(PANELS.shown))
    reset()
    path = encrypted("c4 across.pdf")
    e1 = restored(path, 0, clean=True)
    WIN.active = e1
    away = FakeWidget(WIN, "console:input")
    L.on_activated(away)
    rebuilt()
    wait_for(lambda: e1.id() in V._locked, 20)
    answered()
    stopped = not PANELS.shown
    away.win = None                         # its window reads none now
    L.on_deactivated(away)
    L.on_post_window_command(WIN, "hide_panel", {})
    wait_for(lambda: PANELS.shown, 20)
    check("row 233 #6: a deactivation clears by id, across windows -- asked",
          stopped and P.findui.focused_widget(WIN) is None
          and PANELS.shown == ["Password for c4 across.pdf:"],
          repr(PANELS.shown))

    # #8: find replaced by show_panel output.exec: asked.
    reset()
    path = encrypted("c4 output.pdf")
    e1 = restored(path, 0, clean=True)
    WIN.active = e1
    WIN.other_panel = "find"
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        run_probe(works[0])                 # refused: find is up
        refused = not PANELS.shown and not P._SLOT
        WIN.other_panel = "output.exec"
        L.on_post_window_command(WIN, "show_panel",
                                 {"panel": "output.exec"})
        ticks()
        if len(works) > 1:
            run_probe(works[1])
    check("row 233 #8: find replaced by output.exec -- asked",
          refused and PANELS.shown == ["Password for c4 output.pdf:"],
          repr(PANELS.shown))

    # RF-3b: a panel closed with the focus in the tab -- only hide_panel's
    # hook sees it (T4): asked.
    reset()
    path = encrypted("c4 rf3b.pdf")
    e1 = restored(path, 0, clean=True)
    WIN.active = e1
    WIN.other_panel = "console"
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        run_probe(works[0])                 # refused: the console is up
        refused = not PANELS.shown and not P._SLOT
        WIN.other_panel = None
        L.on_post_window_command(WIN, "hide_panel", {})
        ticks()
        if len(works) > 1:
            run_probe(works[1])
    check("row 233 RF-3b: the console closed with the focus in the tab -- "
          "asked", refused and len(PANELS.shown) == 1, repr(PANELS.shown))

    # RF-5: ctrl+PageDown inside our prompt -- the widget deactivates, the
    # next tab is activated: withdrawn, and that late cancel declines
    # nothing.
    reset()
    path, e1 = locked_front("c4 rf5.pdf")
    nxt = View(Buf(os.path.join(folder(), "next.txt"), "text\n"), WIN)
    L.on_activated(INPUT)
    L.on_deactivated(INPUT)
    activate(nxt)
    ticks()
    check("row 233 RF-5: the next tab activated under our prompt -- withdrawn, "
          "nothing declined", PANELS.up is None and P._declined is None
          and not P._SLOT, repr((PANELS.up, P._declined)))

    # RF-OV: Goto Anything up, its preview of an open tab moves the active
    # sheet with no event: no withdraw, no ask, until it closes.
    reset()
    path, e1 = locked_front("c4 goto.pdf")
    other = View(Buf(os.path.join(folder(), "g.txt"), "text\n"), WIN)
    WIN.active = e1
    L.on_activated(GOTO)
    WIN.active = other                      # the preview, no event
    L.on_post_window_command(WIN, "hide_panel", {})
    answered()
    held = PANELS.up is not None
    L.on_deactivated(GOTO)
    activate(e1)                            # he chose e1 again
    answered()
    check("row 233 RF-OV: Goto Anything's silent preview -- nothing "
          "withdrawn; the chosen tab decides", held and PANELS.up is not None
          and len(PANELS.shown) == 1, repr(PANELS.shown))

    # RF-SH: a sheet in front (no event): the prompt stays; the next tab
    # activation withdraws it (X-PF-SHEET).
    reset()
    path, e1 = locked_front("c4 sheet.pdf")
    WIN.front_sheet = types.SimpleNamespace(view=lambda: None,
                                            is_transient=lambda: False)
    stays = PANELS.up is not None
    nxt = View(Buf(os.path.join(folder(), "after.txt"), "text\n"), WIN)
    WIN.front_sheet = None
    activate(nxt)
    ticks()
    check("row 233 RF-SH: a sheet in front -- the prompt stays; the next "
          "activation withdraws it", stays and PANELS.up is None,
          repr(PANELS.up))

    # P2, cycling: held ctrl+Tab through two locked tabs -- only the one he
    # stops on is asked.
    reset()
    a = restored(encrypted("c4 cycle a.pdf"), 0, clean=True)
    b = restored(encrypted("c4 cycle b.pdf"), 0, clean=True)
    WIN.active = a
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: a.id() in V._locked and b.id() in V._locked, 20)
        for view in (b, a, b, a, b):
            activate(view)
        ticks()
        count = len(works)
        for work in list(works):
            run_probe(work)
    ticks()
    check("row 233 P2: cycling -- each pass a probe, only the tab he stops "
          "on is asked", count >= 5
          and PANELS.shown == ["Password for c4 cycle b.pdf:"],
          repr((count, PANELS.shown)))

    # RF-4c: a window switch activates the incoming window's front tab.
    reset()
    path = encrypted("c4 window.pdf")
    second = Win()
    w2 = View(Buf(path, "\n"), second)
    w2.settings().update({"pdf_pane": True, "pdf_pane_path": path})
    V._locked.add(w2.id())
    sublime._windows[:] = [second, WIN]     # it is the active one now
    try:
        L.on_activated(w2)
        wait_for(lambda: second.panels().shown, 20)
    finally:
        sublime._windows[:] = [WIN, second]
    # The prompt shows in ITS window's input panel (one per window).
    check("row 233 RF-4c: a window switch -- its front tab asked, in its "
          "own window", second.panels().shown == ["Password for c4 "
                                                  "window.pdf:"]
          and not PANELS.shown, repr((second.panels().shown,
                                      PANELS.shown)))


@row(234)
def _():
    # pwfocus C5, the open route (R7, L, A3-1, #7, #9; RF-G). (a) PdfPane:
    # Open on a kept locked tab he declined: asked in place, once, and the
    # password reaches THAT tab. (b) Open on a loaded tab (an encrypted PDF
    # opened with its password): no probe, no prompt. (c) L: Open at a page
    # on a locked tab, a tab whose PDF is missing and a tab still loading:
    # each repeats its own line, never "opened X, but could not turn to
    # page N". (d) Another window's locked tab: its own line, no prompt.
    # (e) Auto-open of a .pdf whose locked tab is open: the binary tab
    # closes. Reverts: no R7 ((b): a prompt on a loaded tab); R7 without
    # T3 ((a): the declined tab not asked); turn_to's old line ((c)); the
    # old "already open in another window" line ((d)).
    # (a)
    reset()
    path, e1 = locked_front("c5 declined.pdf")
    PANELS.cancel()                             # declined (QF2)
    ticks()
    run_for(500)
    declined = P._declined == e1.id()
    asked = len(PANELS.shown)
    P.open_at(WIN, path)
    wait_for(lambda: len(PANELS.shown) > asked, 20)
    once = len(PANELS.shown) == asked + 1
    PANELS.answer(PASSWORD)
    wait_for(lambda: loaded(e1), 20)
    check("row 234 (a) Open on a declined locked tab: asked once in place, "
          "the password opens THAT tab", declined and once and loaded(e1)
          and WIN.find_open_file(path) is e1, repr(PANELS.shown))
    # (b)
    reset()
    path = encrypted("c5 loaded.pdf")
    V._open_pdf(WIN, path, False, None, password=PASSWORD)
    view = WIN.find_open_file(path)
    wait_for(lambda: loaded(view), 20)
    # unlock's probe is in no slot: a real-time wait for a prompt that must
    # not come.
    printed = console(lambda: (P.open_at(WIN, path), answered(),
                               wait_for(lambda: PANELS.shown, 2)))
    check("row 234 (b) Open on a loaded tab: no probe, no prompt (RF-G)",
          not PANELS.shown and "probing the renderer" not in printed
          and loaded(view), repr((PANELS.shown, printed[-200:])))
    # (c)
    reset()
    path, e1 = locked_front("c5 page locked.pdf")
    PANELS.cancel()
    del STATUS[:]
    P.open_at(WIN, path, page=3)
    ticks()
    locked_line = said("PdfPane: c5 page locked.pdf needs a password -- "
                       "PdfPane: Reload asks for it")
    PANELS.cancel()
    reset()
    path = copy_of("c5 page missing.pdf")
    view = restored(path, 1)
    os.remove(path)
    rebuilt()
    wait_for(lambda: "is not there right now" in err(view), 20)
    del STATUS[:]
    P.open_at(WIN, path, page=3)
    ticks()
    missing_line = said("PdfPane: c5 page missing.pdf is not there right "
                        "now -- PdfPane: Reload when it is back")
    reset()
    path = copy_of("c5 page loading.pdf")
    BACKEND.gate.clear()                        # its load held
    try:
        V._open_pdf(WIN, path, False, None)
        view = WIN.find_open_file(path)
        del STATUS[:]
        P.turn_to(WIN, path, 3)
        loading_line = said("PdfPane: loading c5 page loading.pdf...")
    finally:
        BACKEND.gate.set()
    wait_for(lambda: loaded(view), 20)
    check("row 234 (c) L: a page on a locked, a missing and a loading tab -- "
          "each its own line, never \"could not turn to page\"",
          locked_line and missing_line and loading_line
          and not said("could not turn to page"),
          repr((locked_line, missing_line, loading_line, STATUS)))
    # (d)
    reset()
    path = encrypted("c5 elsewhere.pdf")
    second = Win()
    w2 = View(Buf(path, "\n"), second)
    w2.settings().update({"pdf_pane": True, "pdf_pane_path": path})
    V.say_locked(w2, path)
    del STATUS[:]
    P.open_at(WIN, path)
    answered()
    # Real time, on ITS window's panel: that is where a prompt would land.
    wait_for(lambda: second.panels().shown, 2)
    check("row 234 (d) another window's locked tab: its own line, no probe, "
          "no prompt in either window",
          not PANELS.shown and not second.panels().shown
          and not said("checking") and said(
              "PdfPane: c5 elsewhere.pdf needs a password -- PdfPane: Reload "
              "asks for it")
          and not said("already open in another window"),
          repr((second.panels().shown, STATUS)))
    # (e)
    reset()
    path, e1 = locked_front("c5 auto.pdf")
    PANELS.cancel()
    binary = View(Buf(path, "%PDF-1.7 binary\n", scratch=False), WIN)
    L.on_load(binary)
    ticks()
    run_for(500)
    check("row 234 (e) auto-open of a .pdf whose locked tab is open: the "
          "binary tab closes", not binary.valid and e1.valid,
          repr((binary.valid, e1.valid)))


# The (C1-C3) review's rows, ported (review/c1-c3.md): 901-903, 907-909.
@row(901)
def _():
    # The C1-C3 review's F1, pinned directly (the C4-C5 review's F6: C4 took
    # away the route its first row used): the tab stops being locked by any
    # means while our ask is "shown" -- then his Enter reaches _answered's
    # early return, which must let go of the slot (X). Else every later
    # _front for the tab joins a dead ask, and "Reload asks for it" lies.
    # Revert: the early return without the let-go.
    reset()
    path, e1 = locked_front("r1 answered unlocked.pdf")
    shown = P._SLOT.get(WIN.id())
    V._locked.discard(e1.id())              # unlocked, by whatever route
    PANELS.answer(PASSWORD)                 # his Enter
    sublime.drain()
    check("row 901 (review F1) Enter on a tab no longer locked: the shown "
          "ask lets go of the slot", shown is not None
          and shown.state == "shown" and not P._SLOT and not P._CHECKING,
          repr((shown and shown.state, P._SLOT, P._CHECKING)))


def _deferred_hide():
    """Sublime's order for the withdraw (RF-5): hide_panel's on_cancel
    comes 8-9 ms later, not inside the call."""
    real = Win.run_command

    def run_command(self, name, args=None):
        if name == "hide_panel" and PANELS.up is not None:
            sublime.set_timeout(PANELS.cancel, 9)
    Win.run_command = run_command
    return lambda: setattr(Win, "run_command", real)


@row(902)
def _():
    # #11: a withdraw's LATE cancel never touches a re-ask of the same tab.
    # e1 asked and shown; e2 activated (withdraw); e1 activated again (a new
    # ask for e1) -- then the first prompt's on_cancel arrives.
    reset()
    one = encrypted("r2 one.pdf")
    two = encrypted("r2 two.pdf")
    e2 = restored(two, 0, clean=True)
    e1 = restored(one, 0, clean=True)
    undo = _deferred_hide()
    try:
        WIN.active = e1
        rebuilt()
        wait_for(lambda: PANELS.shown, 20)
        first = P._SLOT.get(WIN.id())
        with held_probes() as works:
            WIN.active = e2
            P._front(WIN, activation=True)      # withdraw e1's; e2 asked
            WIN.active = e1
            P._front(WIN, activation=True)      # withdraw e2's; e1 re-asked
            reask = P._SLOT.get(WIN.id())
            run_for(20)                         # the late on_cancel arrives
            held = P._SLOT.get(WIN.id())
            shown = len(PANELS.shown)
            for work in list(works):
                run_probe(work)
            run_for(50)
    finally:
        undo()
    check("row 902 (review, #11) the withdrawn prompt's late cancel leaves "
          "the re-ask of the same tab: it is still the slot's, and it shows",
          first is not None and reask is not None and reask is not first
          and held is reask and len(PANELS.shown) == shown + 1
          and PANELS.shown[-1] == "Password for r2 one.pdf:",
          "held is reask=%s shown=%r" % (held is reask, PANELS.shown))
    PANELS.cancel()


@row(903)
def _():
    # E: a latest verdict for a tab that is stuck (a save mark of another
    # generation on its buffer) writes nothing.
    reset()
    path = encrypted("r3 stuck.pdf")
    view = restored(path, 0, clean=True)
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        V._locked.discard(view.id())
        view.set_status("pdfpane_err", "")
        view.settings().set(V.SAVE_OPEN, [V.process_token(), "gone-gen"])
        stuck = V.stuck(view)
        run_probe(works[0])
    run_for(200)
    check("row 903 (review, E) a stuck tab's verdict writes nothing, no "
          "prompt, nothing left", stuck and view.id() not in V._locked
          and not err(view) and not PANELS.shown and not P._SLOT
          and not P._CHECKING,
          "stuck=%s err=%r shown=%r" % (stuck, err(view), PANELS.shown))
    view.settings().erase(V.SAVE_OPEN)


@row(907)
def _():
    # Step 5's second join: his answer being checked (_CHECKING) while the
    # ask left the slot (withdrawn by a pass to another tab and back): the
    # tab in front is not asked again over his answer.
    reset()
    one = encrypted("r7 one.pdf")
    two = encrypted("r7 two.pdf")
    e2 = restored(two, 0, clean=True)
    e1 = restored(one, 0, clean=True)
    WIN.active = e1
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    with held_probes() as works:
        PANELS.answer(PASSWORD)                 # his answer: a held probe
        checking = P._CHECKING.get(e1.id())
        WIN.active = e2
        P._front(WIN, activation=True)          # a pass to e2 ...
        WIN.active = e1
        P._front(WIN, activation=True)          # ... and back to e1
        slot = P._SLOT.get(WIN.id())
        n = len(works)
        for work in list(works):
            run_probe(work)
        wait_for(lambda: loaded(e1), 20)
        run_for(200)
    check("row 907 (review, join on _CHECKING) back on a tab whose answer is "
          "being checked: no new ask, one prompt only, the answer opens it",
          checking is not None and (slot is None or slot.view.id() != e1.id())
          and loaded(e1) and PANELS.shown == ["Password for r7 one.pdf:"],
          "slot=%r probes=%d shown=%r loaded=%s" % (
              slot and (slot.view.id(), slot.state), n, PANELS.shown,
              loaded(e1)))
    PANELS.cancel()


@row(908)
def _():
    # #2 literally: two probes for ONE tab, the older one last. e1's first
    # probe held; a pass to e2 and back re-asks e1 (a second probe for e1);
    # the newer one answers and shows; then the older one: nothing written,
    # no second prompt.
    reset()
    one = encrypted("r8 one.pdf")
    two = encrypted("r8 two.pdf")
    e2 = restored(two, 0, clean=True)
    e1 = restored(one, 0, clean=True)
    with held_probes() as works:
        WIN.active = e1
        rebuilt()
        wait_for(lambda: works, 20)
        older = works[0]
        WIN.active = e2
        P._front(WIN, activation=True)
        sublime.drain()
        WIN.active = e1
        P._front(WIN, activation=True)
        sublime.drain()
        wait_for(lambda: len(works) >= 3, 5)
        newer = [w for w in works if w is not older][-1]
        run_probe(newer)
        shown = list(PANELS.shown)
        V._locked.discard(e1.id())
        e1.set_status("pdfpane_err", "")
        run_probe(older)
    check("row 908 (review, #2) two probes for one tab, the older last: one "
          "prompt, and the older writes nothing",
          shown == ["Password for r8 one.pdf:"] and PANELS.shown == shown
          and e1.id() not in V._locked and not err(e1),
          repr((len(works), shown, PANELS.shown, err(e1))))
    PANELS.cancel()


@row(909)
def _():
    # A1-6 (a) on the in-place route (C1's rule, now in C3's _probe): the
    # first probe, nothing typed, passes no K-8 late line; his typed
    # answer's probe does.
    reset()
    path = encrypted("r9 late line.pdf")
    view = restored(path, 0, clean=True)
    seen = []
    real = P.sublime.set_timeout

    def capturing(fn, delay=0, late_line=False):
        seen.append(late_line)
        return real(fn, delay, late_line=late_line)
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        P.sublime.set_timeout = capturing
        try:
            works[0]()
        finally:
            P.sublime.set_timeout = real
        sublime.drain()
        wait_for(lambda: PANELS.shown, 5)
        PANELS.answer("not the password")
        P.sublime.set_timeout = capturing
        try:
            works[1]()
        finally:
            P.sublime.set_timeout = real
        sublime.drain()
    # The first probe's delivery is the first capture; C4 adds other
    # delay-0 hand-offs (ticks), none with a late line.
    check("row 909 (review, A1-6 a) the in-place first probe passes no late "
          "line; his typed answer's does",
          seen and seen[0] is False and seen.count(True) == 1
          and seen[-1] is True, repr(seen))
    PANELS.cancel()


# The C4-C5 review's rows, ported (review/c4-c5.md): 910, 912, 913, 915, 916.
@row(910)
def _():
    # The cancel declines only with no panel up (design "The cancel"):
    # RF-HP -- an output panel shown over our prompt cancels it with
    # active_panel() "output.rp". Not declined; when the output panel
    # closes (T4), the tab in front is asked again.
    reset()
    path, e1 = locked_front("r10 output over.pdf")
    WIN.other_panel = "output.rp"
    PANELS.cancel()                         # replaced by the output panel
    sublime.drain()
    declined = P._declined
    WIN.other_panel = None
    L.on_post_window_command(WIN, "hide_panel", {})
    ticks()
    wait_for(lambda: len(PANELS.shown) > 1, 10)
    check("row 910 (review) our prompt replaced by an output panel: not "
          "declined; asked again when it closes",
          declined is None and len(PANELS.shown) == 2,
          repr((declined, PANELS.shown)))
    PANELS.cancel()


@row(912)
def _():
    # QF2: only another TAB clears a decline -- a widget's activation (the
    # palette opened and closed with nothing run) does not.
    reset()
    path, e1 = locked_front("r12 palette.pdf")
    INPUT = FakeWidget(WIN, "input:input")
    PALETTE = FakeWidget(WIN, "command_palette:input")
    L.on_activated(INPUT)
    L.on_deactivated(INPUT)
    activate(e1)
    PANELS.cancel()                         # Escape: declined
    ticks()
    declined = P._declined == e1.id()
    L.on_activated(PALETTE)
    L.on_deactivated(PALETTE)
    activate(e1)                            # the palette closed, nothing run
    answered()
    check("row 912 (review, QF2) a declined tab: the palette opened and "
          "closed -- still declined, not asked",
          declined and P._declined == e1.id() and len(PANELS.shown) == 1,
          repr((P._declined, PANELS.shown)))


@row(913)
def _():
    # The heal (explicit only): a shown ask whose panel is gone without a
    # cancel is dead; his Reload empties it and asks.
    reset()
    path, e1 = locked_front("r13 heal.pdf")
    PANELS.up = None                        # the panel gone, no callback
    del STATUS[:]
    reload_tab(e1)
    ticks()
    wait_for(lambda: len(PANELS.shown) > 1, 10)
    check("row 913 (review, heal) a dead shown ask: Reload asks again",
          len(PANELS.shown) == 2, repr((PANELS.shown, STATUS[-3:])))
    PANELS.cancel()


@row(915)
def _():
    # F at the show: he moves into a focused output panel (the gate lets
    # output.* through) while the probe runs -- the prompt is not shown
    # over his focus; it is asked once he is back in the tab.
    reset()
    path = encrypted("r15 output midprobe.pdf")
    e1 = restored(path, 0, clean=True)
    WIN.active = e1
    OUT = FakeWidget(WIN, "output:output")
    with held_probes() as works:
        rebuilt()
        wait_for(lambda: works, 20)
        WIN.other_panel = "output.exec"
        L.on_activated(OUT)                 # he clicks into the build output
        run_probe(works[0])
        ticks()
        refused = list(PANELS.shown)
        L.on_deactivated(OUT)
        activate(e1)
        ticks()
        for work in works[1:]:
            run_probe(work)
    wait_for(lambda: PANELS.shown, 5)
    check("row 915 (review, F at the show) a focused output panel mid-probe: "
          "no prompt over it; asked back in the tab",
          refused == [] and PANELS.shown == ["Password for r15 output "
                                             "midprobe.pdf:"],
          repr((refused, PANELS.shown)))
    PANELS.cancel()


@row(916)
def _():
    # R7's hand-off (L, #7): PdfPane: Open on a declined locked tab that is
    # BEHIND another tab of its window: focused first, then his explicit
    # ask -- "checking X", and the prompt.
    reset()
    path, e1 = locked_front("r16 behind.pdf")
    PANELS.cancel()                         # declined
    ticks()
    x = View(Buf(os.path.join(folder(), "x16.txt"), "text\n"), WIN)
    activate(x)                             # another tab in front
    ticks()
    P._declined = e1.id()                   # declined still (QF2's case
    #                                         is Open, not the tab switch)
    del STATUS[:]
    asked = len(PANELS.shown)
    P.open_at(WIN, path)
    ticks()
    wait_for(lambda: len(PANELS.shown) > asked, 10)
    check("row 916 (review, R7 hand-off) Open on a declined locked tab "
          "behind another: focused, then his explicit ask",
          len(PANELS.shown) == asked + 1 and said("PdfPane: checking r16 "
                                                  "behind.pdf"),
          repr((PANELS.shown, STATUS)))
    PANELS.cancel()


@row(921)
def _():
    # #4 a: "checking X" is true when said: a probe has started. His Reload
    # when the probe thread does not start (F7's exit): no such line.
    reset()
    path = encrypted("r21 no thread.pdf")
    view = restored(path, 0, clean=True)
    WIN.active = view
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    PANELS.cancel()
    ticks()
    del STATUS[:]
    real = P.threading

    def no_thread(target, daemon=True):
        def start():
            raise RuntimeError("planted (review): can't start thread")
        return types.SimpleNamespace(start=start)
    P.threading = types.SimpleNamespace(Thread=no_thread)
    try:
        reload_tab(view)
        ticks()
    finally:
        P.threading = real
    check("row 921 (review, #4 a) no probe started: no \"checking X\"",
          not said("checking r21") and not P._SLOT, repr((STATUS, P._SLOT)))


@row(922)
def _():
    # The honest model's blind spot: a prompt in ANOTHER window lands in
    # that window's panels. A locked tab in the window not in front, at its
    # load and at PdfPane: Open from the window in front: no prompt in
    # EITHER window (L, #7, THE RULE's "in front").
    reset()
    second = Win()
    path = encrypted("r22 elsewhere.pdf")
    w2 = restored(path, 0, clean=True)
    WIN.views_.remove(w2)
    w2.win = second
    second.views_.append(w2)
    second.active = w2
    rebuilt()
    wait_for(lambda: w2.id() in V._locked, 20)
    run_for(500)
    wait_for(lambda: False, 1)
    at_load = list(second.panels().shown)
    P.open_at(WIN, path)
    ticks()
    run_for(500)
    wait_for(lambda: False, 1)
    at_open = list(second.panels().shown)
    check("row 922 (review) another window's locked tab: no prompt in its "
          "own panel, at its load or at Open from here",
          at_load == [] and at_open == [] and not PANELS.shown,
          repr((at_load, at_open, PANELS.shown)))
    second.panels().cancel()
    sublime._windows.remove(second)


@row(920)
def _():
    # _let_go's identity: an older ask's no-verdict exit never empties a
    # slot a newer ask holds, nor a newer check. e1's probe held; a pass to
    # e2 gives e2 the slot; e1's _verdict then raises.
    reset()
    e2 = restored(encrypted("r20 two.pdf"), 0, clean=True)
    e1 = restored(encrypted("r20 one.pdf"), 0, clean=True)
    real = P._verdict
    with held_probes() as works:
        WIN.active = e1
        rebuilt()
        wait_for(lambda: works, 20)
        older = works[0]
        wait_for(lambda: e2.id() in V._locked, 20)
        WIN.active = e2
        P._front(WIN, activation=True)
        sublime.drain()
        newer = P._SLOT.get(WIN.id())

        def raising(back, path, password):
            raise RuntimeError("planted (review): _verdict raised")
        P._verdict = raising
        try:
            older()
            sublime.drain()
        finally:
            P._verdict = real
        held = P._SLOT.get(WIN.id())
        # ... and his late Enter on a withdrawn, unlocked tab's ask
        stale = P._Ask(WIN, e1, e1.settings().get("pdf_pane_path"))
        V._locked.discard(e1.id())
        P._answered(stale, None, "typed")
        held2 = P._SLOT.get(WIN.id())
        P._CHECKING[e2.id()] = newer
        other = P._Ask(WIN, e2, newer.path)
        P._let_go(other)
        kept_check = P._CHECKING.get(e2.id()) is newer
        P._CHECKING.pop(e2.id(), None)
    check("row 920 (review, _let_go) an older ask's exits leave the newer "
          "ask's slot and check alone", newer is not None and held is newer
          and held2 is newer and kept_check,
          repr((held is newer, held2 is newer, kept_check)))
    P._SLOT.clear()


@row(236)
def _():
    # The (doubled status line): a locked tab shows only the line PdfPane
    # owns. pdfpane_err is "X needs a password -- PdfPane: Reload asks for
    # it"; the pdfpane key holds neither the renderer's raw "is encrypted and
    # needs a password" nor a stale "loading X...". Another failure keeps its
    # raw line there. Revert: the raw text written for a password failure too.
    reset()
    path, e1 = locked_front("c7 one line.pdf")
    check("row 236 a locked tab: its own line only, both keys read",
          err(e1) == "PdfPane: c7 one line.pdf needs a password -- PdfPane: "
          "Reload asks for it" and e1.get_status("pdfpane") == "",
          repr((err(e1), e1.get_status("pdfpane"))))
    PANELS.cancel()
    reset()
    path = copy_of("c7 other failure.pdf")
    view = restored(path, 1)
    BACKEND.geometry_fails = True
    try:
        rebuilt()
        wait_for(lambda: "could not open" in err(view), 20)
    finally:
        BACKEND.geometry_fails = False
    # Batch 3 (b), B-1: no longer its raw line beside its own -- the
    # `pdfpane` key is erased under the handler, which writes the tab's
    # line; the renderer's text is on the console.
    check("row 236 another failure: only its own line, the raw text erased",
          view.get_status("pdfpane") == ""
          and "could not open" in err(view),
          repr((err(view), view.get_status("pdfpane"))))


@row(237)
def _():
    # RF-A's RFA-1: Open on the tab whose prompt is up and focused. The
    # hand-off to the tab would move the focus out of the prompt (ACT-10-
    # OPEN: "open below" true, typed keys lost), so R7 skips it and goes to
    # the join; its on_ready still runs (an auto-open's binary tab closes).
    # With the focus NOT in our prompt the hand-off stays (row 916's order).
    # Revert: the hand-off always.
    focused = []
    real_focus = Win.focus_view

    def spying(self, view):
        focused.append(view.id())
        return real_focus(self, view)
    Win.focus_view = spying
    try:
        reset()
        path, e1 = locked_front("c7 focused.pdf")
        INPUT = FakeWidget(WIN, "input:input")
        L.on_activated(INPUT)
        ticks()
        del STATUS[:], focused[:]
        ran = []
        P.open_at(WIN, path, on_ready=lambda: ran.append(True))
        answered()
        check("row 237 Open with our prompt focused: no hand-off, the join's "
              "line, the focus record kept, one prompt, on_ready ran",
              not focused and said("PdfPane: c7 focused.pdf's password prompt "
                                   "is open below")
              and P.findui.focused_widget(WIN) == INPUT.id()
              and len(PANELS.shown) == 1 and PANELS.up is not None
              and ran == [True],
              repr((focused, STATUS, PANELS.shown, ran)))
        PANELS.cancel()
        reset()
        path, e1 = locked_front("c7 not focused.pdf")
        ticks()
        del focused[:]
        P.open_at(WIN, path)
        answered()
        check("row 237 our prompt up but the focus not in it: the hand-off "
              "stays", focused == [e1.id()], repr(focused))
        PANELS.cancel()
    finally:
        Win.focus_view = real_focus


@row(238)
def _():
    # RF-VK's measured dead view: valid False, sheet_id 0, window None. It
    # reads "widget", and writes no record: note_active and _activated both
    # end at window() None. Revert: note_active's early return gone.
    reset()
    path = copy_of("c7 dead.pdf")
    view, viewer = open_tab(path)
    dead = FakeWidget(None, None)
    dead.is_valid = lambda: False
    P._declined = 424242
    before = dict(P.findui._FOCUS)
    L.on_activated(dead)
    L.on_deactivated(dead)
    ticks()
    check("row 238 a dead view (valid False, sheet_id 0, window None): reads "
          "widget, no record written, no decline touched",
          P.findui.view_kind(dead) == "widget"
          and P.findui._FOCUS == before and P._declined == 424242,
          repr((before, P.findui._FOCUS, P._declined)))
    P._declined = None


@row(239)
def _():
    # The review's row 940, its second half (R3-1): _our_prompt_focused's
    # panel test. A stale slot -- our prompt gone with no cancel, find up and
    # focused -- then Open: the panel test fails, so the hand-off runs, no
    # false "open below", and the refusal is said. Revert: the helper without
    # the panel test.
    focused, real_focus = [], Win.focus_view

    def spying(self, view):
        focused.append(view.id())
        return real_focus(self, view)
    Win.focus_view = spying
    try:
        reset()
        path, e1 = locked_front("r40 stale.pdf")
        PANELS.up = None
        WIN.other_panel = "find"
        L.on_activated(FakeWidget(WIN, "find:input"))
        ticks()
        del STATUS[:], focused[:]
        with held_probes() as works:
            P.open_at(WIN, path)
            ticks()
            handed = list(focused)
            for work in list(works):
                run_probe(work)
        answered()
        check("row 239 (review 940) a stale shown ask under focused find: the "
              "hand-off runs, no \"open below\", the refusal said",
              handed == [e1.id()] and not said("open below")
              and said("close the panel, then PdfPane: Reload"),
              repr((handed, STATUS)))
    finally:
        Win.focus_view = real_focus
        WIN.other_panel = None


@row(235)
def _():
    # The review's F7 (X): a probe that never delivers lets go of the slot.
    # (a) Its thread does not start; (b) _verdict itself raises past its own
    # except. Then a Reload still asks. And F2's rv6: (c) a build's output
    # panel up does not hold the gate -- the prompt shows over it.
    # Reverts: no let-go at either exit ((a), (b)); the gate refusing
    # output.* ((c)).
    for case in ("(a) the thread does not start", "(b) _verdict raises"):
        reset()
        path = encrypted("f7 %s.pdf" % case[:3])
        view = restored(path, 0, clean=True)
        real_threading, real_verdict = P.threading, P._verdict

        def no_thread(target, daemon=True):
            def start():
                raise RuntimeError("planted (the probe): can't start thread")
            return types.SimpleNamespace(start=start)

        def raising(back, path, password):
            raise RuntimeError("planted (the probe): _verdict raised")
        if case.startswith("(a)"):
            P.threading = types.SimpleNamespace(Thread=no_thread)
        else:
            P._verdict = raising
        try:
            rebuilt()
            wait_for(lambda: view.id() in V._locked, 20)
            wait_for(lambda: P._SLOT, 5)            # its ask made ...
            wait_for(lambda: not P._SLOT, 10)       # ... and let go of
            empty = not P._SLOT and not P._CHECKING
        finally:
            P.threading, P._verdict = real_threading, real_verdict
        reload_tab(view)
        wait_for(lambda: PANELS.shown, 20)
        check("row 235 %s: the slot let go, and Reload asks" % case,
              empty and len(PANELS.shown) == 1, repr((empty, PANELS.shown)))
        PANELS.cancel()
    reset()
    path = encrypted("f2 output panel.pdf")
    view = restored(path, 0, clean=True)
    WIN.active = view
    WIN.other_panel = "output.exec"
    rebuilt()
    wait_for(lambda: PANELS.shown, 20)
    check("row 235 (c) the gate: a build's output panel up -- the prompt "
          "shows over it", PANELS.shown == ["Password for f2 output panel.pdf:"],
          repr(PANELS.shown))
    PANELS.cancel()


@row(219)
def _():
    # The interim master patch (b372141), merged: save_probe section 5's
    # arms that rows 216-218 do not already hold, ported to the build's own
    # model, adoption at an event and the poll planted off so only the
    # save's pre acts, after a hookless close as measured. (a) Two clones
    # left behind: the PDF unchanged, the buffer named after it, one view
    # keyed. (b) The PDF that was over RESCUE_LIMIT (gone with (C)):
    # diverted like any other. (c) No .pdf in its name, a byte order mark before
    # its header, no orphan: recognised by the header. (d) The clone made
    # writable by another package, its orphan still there: the orphan
    # decides. (e) No room for a decoy: refused "noroom", the PDF unchanged,
    # nothing made at the refusal path (row 33), the name back. (f) The
    # control: a read-only buffer of blank lines named .txt is written.
    reset()
    path, view, viewer, first = survivor("m a two clones.pdf", marks=False)
    second = clone(first)
    before = read(path)
    del LOG[:]
    with no_event_adoption():
        ctrl_s(first)
        settle(first, clean=True)
    keyed = [v for v in WIN.views_ if v.valid
             and v.settings().get("pdf_pane_path")]
    check("row 219 (a) two clones left behind: the PDF unchanged, the buffer "
          "named after it, one view keyed",
          read(path) == before and writes_at(path) == (0, 0)
          and first.file_name() == path and second.file_name() == path
          and [v.vid for v in keyed] == [first.vid],
          "same=%s at=%r name=%r keyed=%r" % (
              read(path) == before, writes_at(path), first.file_name(),
              [v.vid for v in keyed]))
    reset()
    path, view, viewer, heir = survivor("m b over the limit.pdf",
                                        marks=False)
    before = read(path)
    del LOG[:]
    with no_event_adoption():
        ctrl_s(heir)
        settle(heir, clean=True)
    check("row 219 (b) no size gate: diverted like any other, the PDF "
          "unchanged", read(path) == before and decoy_writes()
          and writes_at(path) == (0, 0) and heir.file_name() == path,
          "same=%s decoys=%r at=%r" % (read(path) == before, decoy_writes(),
                                       writes_at(path)))
    reset()
    path, view, viewer, heir = survivor("m c header.pdf", marks=False,
                                        reload=True)
    named = os.path.join(os.path.dirname(path), "m c header.bin")
    with open(named, "wb") as fh:
        fh.write(b"\xef\xbb\xbf" + read(path))
    heir.buf.name = named               # the buffer named after the .bin
    before = read(named)
    del LOG[:]
    with no_event_adoption():
        ctrl_s(heir)
        run_for(4000)
    check("row 219 (c) no .pdf in its name, a byte order mark before its "
          "header, no orphan: recognised by the header, the file unchanged",
          read(named) == before and writes_at(named)[1] == 0
          and heir.settings().get("pdf_pane_path") == named,
          "same=%s at=%r key=%r" % (read(named) == before, writes_at(named),
                                    heir.settings().get("pdf_pane_path")))
    reset()
    path, view, viewer, heir = survivor("m d writable.pdf")
    heir.buf.read_only = False          # another package cleared it
    before = read(path)
    with no_event_adoption():
        ctrl_s(heir)
        settle(heir)
    check("row 219 (d) the clone made writable, its orphan there: the orphan "
          "decides -- adopted, the mark kept, the PDF unchanged",
          read(path) == before and unwritten(heir) == 1
          and heir.settings().get("pdf_pane_path") == path,
          "same=%s unwritten=%d key=%r" % (
              read(path) == before, unwritten(heir),
              heir.settings().get("pdf_pane_path")))
    reset()
    path, view, viewer, heir = survivor("m e no room.pdf", marks=False)
    before = read(path)
    del LOG[:]
    with no_event_adoption():
        # The full temp folder fails the adopted Viewer's load at the post
        # too: the tab is kept, and with no mark its save line goes (K3).
        said = console(lambda: (no_room(lambda: ctrl_s(heir)),
                                run_for(2500)))
    check("row 219 (e) no room for a decoy: refused \"noroom\", the PDF "
          "unchanged, the name back",
          read(path) == before and writes_at(path)[1] == 0
          and heir.file_name() == path
          and "found no room in the temp folder -- nothing was written"
          in said,
          "same=%s at=%r name=%r said=%r" % (
              read(path) == before, writes_at(path), heir.file_name(),
              said[-300:]))
    reset()
    target = os.path.join(folder(), "m f blank.txt")
    blank = text_tab(target, "\n\n\n")
    blank.buf.read_only = True
    menu_save(blank)
    check("row 219 (f) the control: a read-only buffer of blank lines named "
          ".txt is written", read(target) == b"\n\n\n" and not V.SAVES
          and not blank.settings().get("pdf_pane_path"),
          "%r" % read(target))

def close_as_4213(view, order, heir=None, listed=False):
    """A close as 4213 runs it (R17, R17-REAL): on_pre_close; on_close 20 ms
    later; and the closed view still answers is_valid() with its settings
    -- only gone from its window and its buffer's views. `order` "his": its
    on_close comes before any tick on_pre_close queued (his ctrl+w and the
    tab's x: the tick 7-17 ms after on_close); "api": a tick queued at +0
    runs first, on_close at +21 (the API close). `listed`: the closed view stays among
    its buffer's views as well, the harsher guess (F1: is_valid() is what
    was measured). Returns what the heir was when on_pre_close returned:
    (keyed, has a Viewer)."""
    L.on_pre_close(view)
    at = (bool(heir and heir.settings().get("pdf_pane_path")),
          heir is not None and V.for_view(heir) is not None)

    def gone():
        if view in view.buf.views and not listed:
            view.buf.views.remove(view)
        if view in WIN.views_:
            WIN.views_.remove(view)
        L.on_close(view)
    if order == "api":
        sublime.set_timeout(gone, 21)   # after any tick queued at +0
    else:
        gone()                          # before any queued tick runs
    return at


@row(215)
def _():
    # 15f (A41; design 14.23.17.19 H, the design's row 206, renumbered):
    # the original closed 20 ms into its save's read-back, its Split View
    # clone the heir, in both measured orders -- (a) his close, on_close at
    # +20 and a tick at +30; (b) the API close, a tick at +0 and on_close at
    # +21 -- the closed view answering is_valid() throughout. The heir is
    # keyed and has its Viewer when on_pre_close returns, its read-back ends
    # in its own write_buffer, no fresh tab opens, and it stays with the
    # mark in its file. (c) A close that takes both views, the original
    # first and the clone first: no Viewer left. Reverts: today's tick with
    # its "original stayed" erase ((a), (b)); a tick deciding "stayed" by no
    # on_close yet ((b)); the closed-id skip removed ((c), the clone first).
    for case, order in (("(a) his close", "his"), ("(b) the API close", "api")):
        reset()
        path = copy_of("r17 %s.pdf" % order)
        view, viewer = open_tab(path)
        heir = clone(view)
        mark(viewer)
        before = annots(path)
        READ_MS[0] = 300
        at, armed = [], []
        real_read_back = V.read_back

        def read_back(v, real=real_read_back, view=view, heir=heir,
                      order=order):
            ok = real(v)
            if v.vid == view.vid and not armed:
                armed.append(1)
                sublime.set_timeout(
                    lambda: at.append(close_as_4213(view, order, heir)), 20)
            return ok
        V.read_back = read_back
        try:
            menu_save(view)
            run_for(4000)
            wait_for(lambda: V.for_view(heir) is not None
                     and V.for_view(heir).layout is not None)
            run_for(1500)
        finally:
            V.read_back = real_read_back
        keyed = [v for v in WIN.views_ if v.valid
                 and v.settings().get("pdf_pane_path") == path]
        now = V.for_view(heir)
        check("row 215 %s: the heir keyed with its Viewer when on_pre_close "
              "returns" % case, at == [(True, True)], repr(at))
        check("row 215 %s: the heir stays, keyed, its Viewer loaded, its "
              "read-back ended, no fresh tab" % case,
              [v.vid for v in keyed] == [heir.vid]
              and now is not None and now.layout is not None
              and now.buffer_is_ours() and not V.reading_back(heir)
              and annots(path) == before + 1,
              "at=%r keyed=%r heir=%d viewer=%s layout=%s ours=%s held=%s "
              "%d -> %d" % (
                  at, [v.vid for v in keyed], heir.vid, now is not None,
                  now is not None and now.layout is not None,
                  now is not None and now.buffer_is_ours(),
                  V.reading_back(heir), before, annots(path)))
    # (d) F2: a raise in the original's find wiring, at its close, does not
    # skip the heir's attach (nor, in 4213, every package's on_pre_close
    # after PdfPane's). Revert: the steps unguarded.
    reset()
    path = copy_of("r17 raise.pdf")
    view, viewer = open_tab(path)
    heir = clone(view)
    real_forget = P.findui.forget_view

    def forget(v):
        raise RuntimeError("planted (the probe): forget_view")
    P.findui.forget_view = forget
    try:
        said = console(lambda: close(view, "nein"))
        wait_for(lambda: V.for_view(heir) is not None
                 and V.for_view(heir).layout is not None)
    finally:
        P.findui.forget_view = real_forget
    raised = list(RAISED)
    del RAISED[:]
    check("row 215 (d) a raise in the find wiring at the close: the heir still "
          "gets its Viewer, and on_pre_close itself raises nothing",
          V.for_view(heir) is not None and not raised,
          "viewer=%s raised=%r" % (V.for_view(heir) is not None, raised))
    for case in ("the original first", "the clone first"):
        reset()
        path = copy_of("r17 both %s.pdf" % case[4:10])
        view, viewer = open_tab(path)
        heir = clone(view)
        first, second = (view, heir) if case == "the original first" \
            else (heir, view)
        close_as_4213(first, "his", heir if first is view else None, True)
        run_for(100)
        close_as_4213(second, "his", heir if second is view else None, True)
        run_for(500)
        check("row 215 (c) a close of both, %s: no Viewer left" % case,
              V.for_view(view) is None and V.for_view(heir) is None
              and not V.VIEWERS,
              "viewers=%r" % list(V.VIEWERS))


def hookless_close(view, answer="nein", lingering=False):
    """Close Selected Tabs over a PdfPane tab and another (the CLOSE-SELECTED
    pilot on 437ae58): "Save Changes?" for a dirty buffer -- Ja saves it, its
    hooks running; Nein keeps its changes in the clone (L1b) -- and then the
    tab goes with NO on_pre_close and NO on_close. As measured (the pilot's
    samples, the attack's F1): gone from its window and its buffer's views,
    is_valid() False and its settings empty, at once (the first sample was
    at 100 ms, the settings empty by +215). `lingering`, the routes still
    being counted (R46) guessed as R17's ctrl+w: is_valid() True, its
    settings readable, still among its buffer's views. Its Viewer, if it
    has one, is left in VIEWERS: an orphan."""
    if answer == "ja" and view.buf.dirty():
        save_buffer(view.buf, origin=view)
    view.win.views_.remove(view)
    if not lingering:
        view.buf.views.remove(view)
        view.valid = False
        view._s = ViewSettings()


@contextlib.contextmanager
def no_event_adoption():
    """I2's adoption at an event and at the orphan's poll, planted off (row
    217): only a save's own pre can adopt."""
    planted = []
    for owner, name in ((V, "adopt_survivor"), (V.Viewer, "_hand_on")):
        if hasattr(owner, name):
            planted.append((owner, name, getattr(owner, name)))
            setattr(owner, name, lambda *a, **k: None)
    try:
        yield
    finally:
        for owner, name, real in planted:
            setattr(owner, name, real)


def survivor(name, marks=True, answer="nein", lingering=False, reload=False):
    """A PdfPane tab, its Split View clone, the tab closed without a hook:
    (path, the closed view, its orphan Viewer, the clone). `reload`: a
    plugin reload after the close, which empties VIEWERS."""
    path = copy_of(name)
    view, viewer = open_tab(path)
    heir = clone(view)
    if marks:
        mark(viewer)
    run_for(500)
    hookless_close(view, answer, lingering)
    if reload:
        viewer.close()
        V.VIEWERS.clear()
        V._SHARED.clear()
    return path, view, viewer, heir


SURVIVOR_SAVES = {
    "ctrl+s": lambda view: ctrl_s(view),
    "Save All": lambda view: close_all(WIN, "save_all"),
    "a focus-lost save": lambda view: (FOCUS_LOST.__setitem__(0, True),
                                       deactivate(view), run_queued()),
}


def decoy_writes():
    return [e for e in LOG if e[0] == "write"
            and os.path.basename(e[1] or "").startswith("pdfpane-save-")]


def settle(heir, clean=False):
    """The editor's loop past a save: the read-back, the clone's Viewer."""
    run_for(2500)
    wait_for(lambda: V.for_view(heir) is not None
             and V.for_view(heir).layout is not None
             and (not clean or not heir.is_dirty()))
    run_for(1500)


def dirty_without_marks(view):
    """Dirty with no mark (an undone one): Save All and a focus-lost save
    save a dirty buffer only."""
    view.buf.scratch = False
    view.buf.modified = True


def adopted_ok(heir, path, marks):
    """The clone adopted: keyed after the PDF, its Viewer loaded, `marks`
    pending in its list and its mirror. The loop runs first: the orphan's
    poll is a timer."""
    run_for(1000)
    wait_for(lambda: V.for_view(heir) is not None
             and V.for_view(heir).layout is not None)
    run_for(500)
    now = V.for_view(heir)
    ok = (heir.settings().get("pdf_pane_path") == path
          and now is not None and now.layout is not None
          and len(now.pending) == marks
          and len(heir.settings().get("pdf_pane_pending") or []) == marks)
    return ok, "key=%r viewer=%s pending=%r list=%r" % (
        heir.settings().get("pdf_pane_path"), now is not None,
        len(now.pending) if now is not None else None,
        len(heir.settings().get("pdf_pane_pending") or []))


@row(216)
def _():
    # 15g, I2 (A42; design 14.23.17.19 I, the design's row 208, renumbered;
    # with the attack's F1, F4 and F9): a hookless close (Close Selected
    # Tabs) of a PdfPane tab with its Split View clone open, the closed view
    # is_valid() False with empty settings (as measured) or lingering as
    # R17's (the routes being counted). (a) The clone's on_activated adopts
    # it: keyed, its Viewer attached, the orphan's mark in its list, the
    # orphan closed. (b) With no event (the clone in another group, no
    # on_activated: F1), the orphan's poll adopts it -- its test before the
    # is_valid() one. (c) Then ctrl+s writes the mark once into the PDF.
    # (d) Ja (the mark written through the decoy, then the close): adopted
    # with no mark, clean after its read-back. (e) Both views closed: the
    # orphan closes itself. (f) The first text command adopts it. (g) F4: a
    # kept tab (no Viewer) with a mark, its settings still readable at the
    # clone's on_activated: the mark adopted. (h) F9: two clones, the first
    # adopted at its on_activated, the orphan's queued hand-over and the
    # second's command after it: one keyed view, the mark once.
    # Reverts: no adoption; adoption without the orphan's marks; liveness
    # by is_valid(); the poll's test after is_valid() (F1); no closed-view
    # source (F4); adopt without its re-test (F9).
    for lingering in (False, True):
        model = "lingering" if lingering else "gone"
        for arm, event in (("(a) on_activated", "activated"),
                           ("(b) no event, the orphan's poll", None),
                           ("(f) the first text command", "command")):
            reset()
            path, view, viewer, heir = survivor(
                "i2 %s %s.pdf" % (arm[1], model), lingering=lingering)
            marks = annots(path)
            if event == "activated":
                hook(heir, "on_activated")
            elif event == "command":
                key(heir)
            at_once = heir.settings().get("pdf_pane_path") == path
            ok, said = adopted_ok(heir, path, 1)
            check("row 216 %s, %s: adopted%s -- keyed, its Viewer attached, "
                  "the orphan's mark in its list, the orphan closed"
                  % (arm, model, "" if event is None else " at once"),
                  ok and (event is None or at_once)
                  and viewer not in V.VIEWERS.values(),
                  "%s at_once=%s orphan=%s" % (
                      said, at_once, viewer in V.VIEWERS.values()))
            ctrl_s(heir)
            run_for(2500)
            check("row 216 (c) after %s, %s: ctrl+s writes the mark once into "
                  "the PDF" % (arm, model),
                  annots(path) == marks + 1 and is_pdf(path)
                  and not unwritten(heir) and not heir.is_dirty(),
                  "%d -> %d pdf=%s unwritten=%d dirty=%s" % (
                      marks, annots(path), is_pdf(path), unwritten(heir),
                      heir.is_dirty()))
    # (d) Ja.
    reset()
    path, view, viewer, heir = survivor("i2 d ja.pdf", answer="ja")
    written = annots(path)
    run_for(1000)
    wait_for(lambda: V.for_view(heir) is not None
             and V.for_view(heir).layout is not None
             and not heir.is_dirty())
    run_for(1500)
    ok, said = adopted_ok(heir, path, 0)
    check("row 216 (d) Ja: the mark in the PDF, the clone adopted with no "
          "mark, clean after its read-back",
          ok and not heir.is_dirty() and is_pdf(path)
          and V.for_view(heir).buffer_is_ours() and not V.reading_back(heir),
          "%s annots=%d dirty=%s" % (said, written, heir.is_dirty()))
    # (e) both closed.
    reset()
    path, view, viewer, heir = survivor("i2 e both.pdf")
    hookless_close(heir)
    run_for(1500)
    check("row 216 (e) both views closed without a hook: the orphan closes "
          "itself", not V.VIEWERS, "viewers=%r" % list(V.VIEWERS))
    # (g) F4: a kept tab with a mark.
    reset()
    path = copy_of("i2 g kept.pdf")
    view, viewer = open_tab(path)
    heir = clone(view)
    mark(viewer)
    run_for(500)
    V._kept(view, path, "planted (the probe): its reload failed")
    kept = V.for_view(view) is None and unwritten(view) == 1
    hookless_close(view, lingering=True)
    hook(heir, "on_activated")
    ok, said = adopted_ok(heir, path, 1)
    check("row 216 (g) a kept tab with a mark, its settings readable at the "
          "clone's on_activated: the mark adopted", kept and ok,
          "kept=%s %s" % (kept, said))
    # (h) F9: two clones.
    reset()
    path, view, viewer, first = survivor("i2 h two.pdf")
    second = clone(first)
    viewer.poll()                       # its hand-over queued, not yet run
    hook(first, "on_activated")
    key(second)
    run_for(1500)
    keyed = [v for v in WIN.views_ if v.valid
             and v.settings().get("pdf_pane_path")]
    ok, said = adopted_ok(first, path, 1)
    check("row 216 (h) two clones, the hand-over queued: one adopted, the "
          "mark once, the other left a clone",
          ok and [v.vid for v in keyed] == [first.vid],
          "%s keyed=%r" % (said, [v.vid for v in keyed]))

@row(217)
def _():
    # 15g, I1 (A42; design 14.23.17.19 I, the design's row 209, renumbered;
    # with the attack's F1-F3, F5 and F7): a hookless close (Close Selected
    # Tabs, Nein) leaves the Split View clone unkeyed, the closed view
    # is_valid() False with empty settings (as measured) or, for the routes
    # being counted, lingering as R17's; adoption at an event and at the
    # orphan's poll planted off, so only the save's own pre can see it.
    # ctrl+s, Save All and a focus-lost save of the clone.
    # (a) The orphan holding a mark, the save before its first tick: adopted
    # at the pre, refused "not open", the mark kept, the PDF's bytes
    # unchanged, the orphan closed; the clone's Viewer comes at the post,
    # and the next ctrl+s writes the mark once. (a') After the orphan's
    # first tick, which closes it (is_valid() False): the content route
    # diverts, the PDF unchanged (the mark is lost with I1 alone: I2 keeps
    # it, row 216); modelled by closing the orphan, as I1's own poll does.
    # (b) No mark: diverted, the PDF unchanged, clean after
    # its read-back. (c) No orphan (a plugin reload): the content route
    # diverts, the PDF unchanged; also (c) over a PDF another program gave
    # a byte order mark, over one with no header at all, with the PDF's own
    # bytes standing in the read-only buffer, and over a deleted PDF (no
    # file made at its name). (d) Controls: a writable text buffer of blank
    # lines Saved As over a PDF is written; a raw PDF opened as text saves
    # normally; a raise planted in the recognition lets a .txt save go on,
    # and refuses a PDF's at the T-child. (e) F7: with the original live,
    # only the clone's pre comes: it does the original's work, the mark
    # written once.
    # Reverts: today's _open; C-36 unamended; the content route without
    # its read-only test; a raise refusing every save; a raise letting
    # every save go on; the five-byte head test; no extension test; no
    # PDF-bytes test; C-36's live keyed view only counting (F7).
    for route, act in SURVIVOR_SAVES.items():
        for lingering in (False, True):
            case = "%s, %s" % (route, "lingering" if lingering else "gone")
            reset()
            path, view, viewer, heir = survivor("i1 a %s.pdf" % case,
                                                lingering=lingering)
            before, marks = read(path), annots(path)
            with no_event_adoption():
                act(heir)
                settle(heir)
            now = V.for_view(heir)
            check("row 217 (a) %s, the orphan holding a mark: adopted at the "
                  "pre and refused \"not open\", the mark kept, the PDF's "
                  "bytes unchanged, the orphan closed, the clone's Viewer "
                  "attached at the post" % case,
                  read(path) == before
                  and heir.settings().get("pdf_pane_path") == path
                  and unwritten(heir) == 1 and heir.is_dirty()
                  and viewer not in V.VIEWERS.values()
                  and now is not None and len(now.pending) == 1
                  and not decoy_writes(),
                  "same=%s key=%r unwritten=%d dirty=%s orphan=%s viewer=%s "
                  "decoys=%r line=%r" % (
                      read(path) == before, heir.settings().get(
                          "pdf_pane_path"), unwritten(heir), heir.is_dirty(),
                      viewer in V.VIEWERS.values(), now is not None,
                      decoy_writes(), line(heir)))
            if route == "ctrl+s":
                ctrl_s(heir)
                run_for(2500)
                check("row 217 (a) %s: the next ctrl+s writes the mark once"
                      % case, annots(path) == marks + 1 and is_pdf(path)
                      and not unwritten(heir),
                      "%d -> %d pdf=%s unwritten=%d" % (
                          marks, annots(path), is_pdf(path), unwritten(heir)))
    for route, act in SURVIVOR_SAVES.items():
        reset()
        path, view, viewer, heir = survivor("i1 a2 %s.pdf" % route)
        before = read(path)
        with no_event_adoption():
            # I1 alone: the orphan's poll closes it at its is_valid() test
            # within 0.27 s (F1, measured), the mark with it.
            viewer.close()
            run_for(1000)
            gone = viewer not in V.VIEWERS.values()
            del LOG[:]
            act(heir)
            settle(heir)
        check("row 217 (a') %s, after the orphan's first tick closed it: the "
              "content route diverts, the PDF's bytes unchanged" % route,
              gone and read(path) == before and decoy_writes()
              and writes_at(path) == (0, 0)
              and heir.settings().get("pdf_pane_path") == path,
              "gone=%s same=%s decoys=%r at=%r key=%r" % (
                  gone, read(path) == before, decoy_writes(), writes_at(path),
                  heir.settings().get("pdf_pane_path")))
    for route, act in SURVIVOR_SAVES.items():
        for arm, reload in (("(b) no mark", False),
                            ("(c) no orphan, a plugin reload", True)):
            reset()
            path, view, viewer, heir = survivor(
                "i1 %s %s.pdf" % (arm[1], route), marks=False, reload=reload)
            if route != "ctrl+s":
                dirty_without_marks(heir)
            before = read(path)
            del LOG[:]
            with no_event_adoption():
                act(heir)
                settle(heir, clean=True)
            now = V.for_view(heir)
            check("row 217 %s, %s: diverted to the decoy, the PDF's bytes "
                  "unchanged, the clone keyed after its own file, clean after "
                  "its read-back, its Viewer attached" % (arm, route),
                  read(path) == before and decoy_writes()
                  and writes_at(path) == (0, 0)
                  and heir.settings().get("pdf_pane_path") == path
                  and heir.file_name() == path and not heir.is_dirty()
                  and now is not None and now.buffer_is_ours()
                  and viewer not in V.VIEWERS.values(),
                  "same=%s decoys=%r at=%r key=%r name=%r dirty=%s viewer=%s "
                  "ours=%s orphan=%s" % (
                      read(path) == before, decoy_writes(), writes_at(path),
                      heir.settings().get("pdf_pane_path"), heir.file_name(),
                      heir.is_dirty(), now is not None,
                      now is not None and now.buffer_is_ours(),
                      viewer in V.VIEWERS.values()))

    def bom(path):
        with open(path, "wb") as fh:
            fh.write(b"\xef\xbb\xbf" + original)

    def headerless(path):
        with open(path, "wb") as fh:
            fh.write(original.replace(b"%PDF-", b"\n", 1))

    def bytes_in_buffer(path):
        heir.buf.text = original.decode("latin-1")
        heir.buf.modified = False

    for name, change in (("a byte order mark", bom),
                         ("no header", headerless),
                         ("its own bytes in the buffer", bytes_in_buffer),
                         ("deleted", os.remove)):
        reset()
        path, view, viewer, heir = survivor("i1 c %s.PDF" % name[:9],
                                            marks=False, reload=True)
        original = read(path)
        change(path)
        before = read(path) if os.path.exists(path) else None
        del LOG[:]
        with no_event_adoption():
            ctrl_s(heir)
            run_for(4000)
        after = read(path) if os.path.exists(path) else None
        check("row 217 (c) %s, no orphan: recognised by its content, the "
              "PDF's bytes unchanged%s" % (
                  name, ", no file made at its name" if before is None
                  else ""),
              after == before and writes_at(path)[1] == 0
              and heir.settings().get("pdf_pane_path") == path,
              "same=%s at=%r key=%r" % (after == before, writes_at(path),
                                        heir.settings().get("pdf_pane_path")))
    # (d) the controls.
    reset()
    pdf = copy_of("i1 d blank.pdf")
    blank = text_tab(os.path.join(folder(), "i1 d blank.txt"), "\n\n\n")
    blank.buf.name = pdf                # Save As onto the PDF: his choice
    menu_save(blank)
    check("row 217 (d) a writable text buffer of blank lines Saved As over a "
          "PDF: written, no false recognition",
          read(pdf) == b"\n\n\n" and not V.SAVES
          and not blank.settings().get("pdf_pane_path"),
          "%r" % read(pdf)[:20])
    reset()
    raw = copy_of("i1 d raw.pdf")
    edited = read(raw).decode("latin-1") + "% edited\n"
    buf = Buf(raw, edited, modified=True, scratch=False)
    buf.state = ("read", raw)
    as_text = View(buf, WIN)
    menu_save(as_text)
    check("row 217 (d) a raw PDF opened as text saves normally",
          read(raw) == edited.encode("latin-1") and not V.SAVES
          and not as_text.settings().get("pdf_pane_path"),
          "%d bytes" % len(read(raw)))
    real_recognise = V.pdfpane_buffer

    def recognise(view):
        raise RuntimeError("planted (the probe): recognition")
    for name, expect_written in (("i1 d raise.txt", True),
                                 ("i1 d raise.pdf", False)):
        reset()
        if name.endswith(".pdf"):
            target = copy_of(name)
            original = read(target)
            buf = Buf(target, original.decode("latin-1") + "% edited\n",
                      modified=True, scratch=False)
            buf.state = ("read", target)
            saved = View(buf, WIN)
        else:
            target = os.path.join(folder(), name)
            saved = text_tab(target, "his text\n")
            original = read(target)
        V.pdfpane_buffer = recognise
        try:
            menu_save(saved)
            run_for(2500)
        finally:
            V.pdfpane_buffer = real_recognise
        refused = [e for e in LOG if e[0] == "write"
                   and REFUSAL_FOLDER in (e[1] or "")]
        if expect_written:
            check("row 217 (d) a raise planted in the recognition, a .txt: "
                  "the save goes on", read(target) == b"his text\n"
                  and not refused, "%r refused=%r" % (read(target), refused))
        else:
            check("row 217 (d) a raise planted in the recognition, a PDF: "
                  "refused at the T-child, the PDF's bytes unchanged, its "
                  "name back", read(target) == original and len(refused) == 1
                  and saved.file_name() == target and saved.is_dirty(),
                  "same=%s refused=%r name=%r dirty=%s" % (
                      read(target) == original, refused, saved.file_name(),
                      saved.is_dirty()))
    # (e) F7: only the clone's pre comes, the original live and keyed.
    reset()
    path = copy_of("i1 e clone only.pdf")
    view, viewer = open_tab(path)
    other = clone(view)
    before = annots(path)
    mark(viewer)
    HOOKS[0] = "once"                   # only the saving view's hooks
    try:
        menu_save(other)
        run_for(2500)
    finally:
        HOOKS[0] = "per-view"
    check("row 217 (e) the original live, only the clone's pre: it does the "
          "original's work, the mark written once, the clone not adopted",
          annots(path) == before + 1 and is_pdf(path) and not viewer.pending
          and not other.settings().get("pdf_pane_path"),
          "%d -> %d pdf=%s pending=%d key=%r" % (
              before, annots(path), is_pdf(path), len(viewer.pending),
              other.settings().get("pdf_pane_path")))

@row(203)
def _():
    # Review F1: a note panel open on a mark while another program gives
    # that mark's number to ANOTHER mark. The commit applies M3's
    # whole-record rule to the open panel: the record under the number is
    # not the one the panel opened on, so the note is "gone" -- his text in
    # the console, no reopen, nothing written into the other mark. (a) and
    # (b) by the model's move (another program reusing a number), (c) and
    # (d) by a real `mutool clean -gggg`, as a LaTeX rebuild renumbers;
    # notes with other text, and highlights with none (equal contents, so
    # only the record can tell them apart).
    def renumbered(path, real):
        """The read records before, and {obj: record} after another
        program renumbered the file (in place)."""
        before = {a.obj: a for a in REAL.annotations(path)}
        if real:
            cleaned = path + ".cleaned.pdf"
            R.subprocess.run(["mutool", "clean", "-gggg", path, cleaned],
                             capture_output=True, timeout=120)
            after = {a.obj: a for a in REAL.annotations(cleaned)}
            moved = [o for o in sorted(before) if o in after and (
                after[o].contents, after[o].rects) != (before[o].contents,
                                                       before[o].rects)]
            return before, after, moved, lambda: (
                shutil.copyfile(cleaned, path), os.unlink(cleaned))
        return before, None, None, None

    for case, highlights, real in (
            ("(a) notes, the number moved to a colleague's", False, False),
            ("(b) empty highlights, the number moved to a colleague's",
             True, False),
            ("(c) notes, mutool clean -gggg", False, True),
            ("(d) empty highlights, mutool clean -gggg", True, True)):
        reset()
        path = copy_of("panel renumbered %s.pdf" % case[:3], SMALL)
        if real:
            if highlights:
                REAL.write_annotations(path, [R.PageAnnotation(
                    0, "Highlight", [(72.0, 100.0 + 25 * i, 200.0,
                                      118.0 + 25 * i)], "",
                    (1.0, 1.0, 0.0)) for i in range(10)])
            else:
                saved_notes(path, ["note %d" % i for i in range(12)])
        elif highlights:
            REAL.write_annotations(path, [R.PageAnnotation(
                0, "Highlight", [(72.0, 300.0, 200.0, 318.0)], "",
                (1.0, 1.0, 0.0))], author="him")
            REAL.write_annotations(path, [R.PageAnnotation(
                0, "Highlight", [(72.0, 500.0, 200.0, 518.0)], "",
                (0.0, 1.0, 0.0))], author="a colleague")
        else:
            saved_notes(path, ["his note"], author="him")
            saved_notes(path, ["colleague's note"], author="a colleague",
                        colour=(0.0, 1.0, 0.0))
        before, after, moved, swap = renumbered(path, real)
        view, viewer = open_tab(path)
        annots_ready(viewer)
        kinds = [a for a in viewer.annots_by_page[0]
                 if a.kind == ("Highlight" if highlights else "Text")]
        if real:
            if not moved:
                raise RuntimeError("the renumbering moved no mark")
            his = [a for a in kinds if a.obj == moved[0]][0]
            open_note(view, viewer, his)
            swap()
            other = after[his.obj]
        else:
            his, hers = kinds
            open_note(view, viewer, his)
            move_into(path, his.obj, hers.obj)
            other = hers
        viewer.stat()
        read_again(viewer, path)
        del STATUS[:]
        said = console(lambda: (PANELS.answer("HIS TYPED TEXT"),
                                sublime.drain()))
        reopened = PANELS.up is not None
        if reopened:                # the old rule: a second Enter writes
            PANELS.answer(PANELS.widgets[-1].text)
            sublime.drain()
        status = list(STATUS)
        ctrl_s(view)
        landed = [(a.obj, a.contents, a.author) for a in REAL.annotations(path)
                  if "HIS TYPED TEXT" in (a.contents or "")]
        check("row 203 %s: the commit says the note is gone, his text in the "
              "console, and nothing lands in the other mark" % case,
              not landed and not reopened
              and any("that note is gone" in m for m in status)
              and "HIS TYPED TEXT" in said
              and any(a.obj == his.obj and V.same_record(other, a)
                      and a.contents == other.contents
                      for a in REAL.annotations(path)),
              "landed=%r reopened=%s status=%r" % (landed, reopened,
                                                  status[-2:]))


@row(204)
def _():
    # Review F2: a note holding a character outside the BMP. (a) His own,
    # added and saved, then ctrl+z and saved again: removed, no orphan
    # line. (b) A colleague's, edited and saved: written. Revert: the
    # flush script's surrogate join off (both orphaned as "changed by
    # another program", the tab clean).
    reset()
    path = copy_of("emoji.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.note_at(0, 300.0, 400.0, "looks good \U0001F44D")
    ctrl_s(view)
    run_for(1500)
    written = notes_in(path)
    P.PdfPaneUndoMarkCommand(view).run(None)
    said = console(lambda: ctrl_s(view))
    run_for(1500)
    check("row 204 (a): his own emoji note, ctrl+z then save: removed, no "
          "orphan line",
          written == ["looks good \U0001F44D"] and notes_in(path) == []
          and "not written" not in said,
          ascii((written, notes_in(path), said[-200:])))
    reset()
    path = copy_of("emoji theirs.pdf", SMALL)
    saved_notes(path, ["\U0001F600 from a colleague"], author="a colleague")
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.note_annotation(record_of(viewer, "\U0001F600 from a colleague"),
                           "his fix \U00020000")
    said = console(lambda: ctrl_s(view))
    check("row 204 (b): a colleague's emoji note, edited and saved: written",
          len(notes_in(path)) == 1
          and notes_in(path)[0].startswith("his fix \U00020000")
          and "not written" not in said and not unwritten(view),
          ascii((notes_in(path), said[-200:])))


@row(205)
def _():
    # Review F3: a Save As whose target Sublime never creates (no parent
    # folder). Its save line names the target with the target's cause;
    # one more mark rewrites it (refresh_save_status) with the new count
    # and still of the target, never of the PDF, which is there. Revert:
    # the refresh names pdf_pane_path ("your 2 marks are not in <the
    # PDF> yet -- ... deleted or moved").
    reset()
    path = copy_of("status after saveas.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(os.path.dirname(path), "no such folder", "out.pdf")
    save_as(view, target)
    first = view.get_status("pdfpane_save") or ""
    run_for(2500)
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))
    second = view.get_status("pdfpane_save") or ""
    check("row 205: after a Save As that created nothing, the save line and "
          "its refresh name the target, never the PDF",
          "not in out.pdf" in first and "your 2 marks are not in out.pdf" in
          second and os.path.basename(path) not in first + second
          and os.path.isfile(path),
          repr((first, second)))
    # (c) Review round 2, N2: the target with the PDF's own file name in
    # another folder (a backup copy's common shape). The refresh still
    # names the target, kept by its path -- never the PDF, which is there.
    # Revert: the target kept by its basename (read as the PDF's line). Its
    # cause is "not left" since batch 2 item 1: the target never existed,
    # so the Save As left no file there (it was "missing", "deleted or
    # moved", before).
    reset()
    path = copy_of("same name.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(os.path.dirname(path), "no such folder",
                          "same name.pdf")
    save_as(view, target)
    run_for(2500)
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))
    kept = V.save_reason(view)
    line = view.get_status("pdfpane_save") or ""
    check("row 205 (c): a target named like the PDF in another folder: the "
          "refresh keeps the target, by its path",
          kept == ("not left", target) and os.path.isfile(path),
          repr((kept, line)))
    # (d) The review's row 904, by its text: the line names that target
    # with its folder, so it never reads as the PDF's ("not in same
    # name.pdf yet" is what the PDF's own line would say). Revert: the
    # basename only.
    check("row 205 (d): the line names the target with its folder, never "
          "as the PDF",
          "your 2 marks are not in same name.pdf (in %s) yet"
          % os.path.dirname(target) in line
          and "not in same name.pdf yet" not in line, repr(line))
    # (b) A line said of the PDF follows the PDF's name: a ctrl+s refused
    # at a read-only PDF, the PDF renamed and followed, one more mark: the
    # refresh names it as it is called now. Revert: the name kept always
    # (the old name, which is gone).
    reset()
    path = copy_of("status before rename.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    read_only(path)
    ctrl_s(view)
    first = view.get_status("pdfpane_save") or ""
    writable(path)
    WIN.active = view
    palette_rename(WIN, "status renamed.pdf")
    new = os.path.join(os.path.dirname(path), "status renamed.pdf")
    followed = V.follow_rename(view, new)
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))
    second = view.get_status("pdfpane_save") or ""
    ctrl_s(view)            # written under its new name, as row 2's save
    check("row 205 (b): a line said of the PDF names it as it is called "
          "after a rename",
          followed and "not in status before rename.pdf" in first
          and "your 2 marks are not in status renamed.pdf" in second
          and annots(new) == 2 and not unwritten(view),
          repr((followed, first, second, annots(new))))


@row(206)
def _():
    # Review F5: a Save As onto a dangling symlink (link.pdf -> a missing
    # file). (a) Sublime's write lands at the link's destination and the
    # copy over it fails: the destination Sublime made is removed, the link
    # is left as his, and the line says nothing was written there -- the
    # destination holds nothing. (b) The destination's folder is missing,
    # so Sublime's write fails: "did not create", the link left. Both: the
    # PDF unchanged, the mark pending, the tab back on the PDF. Revert: the
    # removal at the link itself (his symlink gone, the page lines left at
    # the destination under "nothing was written there").
    for case in ("(a) the copy over fails", "(b) Sublime's write fails"):
        reset()
        path = copy_of("dangling %s.pdf" % case[:3])
        before = read(path)
        view, viewer = open_tab(path)
        mark(viewer)
        folder = os.path.dirname(path)
        elsewhere = os.path.join(folder, "elsewhere" if case.startswith("(a)")
                                 else "no such folder")
        if case.startswith("(a)"):
            os.mkdir(elsewhere)
        dest = os.path.join(elsewhere, "dest.pdf")
        link = os.path.join(folder, "link.pdf")
        os.symlink(dest, link)
        undo = copy_over_fails("at the open") if case.startswith("(a)") \
            else (lambda: None)
        try:
            said = save_as(view, link)
        finally:
            undo()
        words = ("nothing was written there" if case.startswith("(a)")
                 else "did not create link.pdf -- nothing was written there")
        check("row 206 %s onto a dangling symlink: the link left, nothing at "
              "its destination, a true line" % case,
              os.path.islink(link) and os.readlink(link) == dest
              and not os.path.lexists(dest)
              and any(words in m for m in said)
              and read(path) == before and view.file_name() == path
              and unwritten(view) == 1,
              "link=%s dest=%s said=%r" % (os.path.islink(link),
                                           os.path.lexists(dest), said[-1:]))
        os.unlink(link)


@row(207)
def _():
    # Review F6 (a): one object on two pages (row 199's file), an edit
    # through page 1 and a removal through page 2, one flush. The removal
    # takes page 2's entry only (M8), so the edit is the mark's on page 1
    # and is written there (M7 by the mark's identity, (page, number)).
    # Revert: M7 by the number alone (the edit dropped silently).
    reset()
    path = copy_of("two pages, edit and remove.pdf", SMALL)
    saved_notes(path, ["on two pages"])
    obj = [a for a in REAL.annotations(path)
           if a.contents == "on two pages"][0].obj
    rc, out, err = REAL._run_js(DUPLICATE % {"to": 1, "obj": obj}, path)
    if "DUPLICATED" not in out:
        raise RuntimeError((out, err))
    view, viewer = open_tab(path)
    annots_ready(viewer)
    one = record_of(viewer, "on two pages")
    two = record_of(viewer, "on two pages", page=1)
    viewer.note_annotation(one, "his edit through page 1")
    viewer.remove_annotation(two)
    said = console(lambda: ctrl_s(view))
    left = [(a.page, a.contents) for a in REAL.annotations(path)
            if a.obj == obj]
    check("row 207: an edit through page 1 and a removal through page 2 of "
          "one object: page 2's entry gone, the edit written on page 1",
          left == [(0, "his edit through page 1")]
          and "not written" not in said and not unwritten(view),
          "left=%r said=%r" % (left, said[-200:]))


@row(208)
def _():
    # Review F6 (b): row 197 (c) and (d) in an heir. "mid" pending on the
    # file's "old", the panel opened on the tab, the tab closed onto its
    # clone (C8), ctrl+s in the heir while the panel is up, then Enter: the
    # heir's flush rebases the panel (open panels are the buffer's), so
    # PdfPane's own write is neither "another program" ("keep") nor "gone"
    # ("claim"). Revert: the panels a Viewer's own (the heir rebases none).
    settings = V.settings()
    kept = settings.get("annotation_author"), settings.get("annotation_edit")
    for mode in ("keep", "claim"):
        reset()
        settings.set("annotation_author", "R. Marginal")
        settings.set("annotation_edit", mode)
        try:
            path = copy_of("rebased heir %s.pdf" % mode, SMALL)
            saved_notes(path, ["old"], author="a colleague")
            view, viewer = open_tab(path)
            annots_ready(viewer)
            viewer.note_annotation(record_of(viewer, "old"), "mid")
            heir = clone(view)
            open_note(view, viewer, record_of(viewer, "old"))
            close(view, "nein")
            sublime.drain()
            wait_for(lambda: V.for_view(heir) is not None
                     and V.for_view(heir).layout is not None)
            run_for(1500)
            annots_ready(V.for_view(heir))
            ctrl_s(heir)
            run_for(1500)
            del STATUS[:]
            PANELS.answer("new")
            sublime.drain()
            status = list(STATUS)
            ctrl_s(heir)
        finally:
            settings.set("annotation_author", kept[0] or "")
            settings.set("annotation_edit", kept[1] or "keep")
        notes = notes_in(path)
        check("row 208: \"%s\", a save in the heir while the panel is open: "
              "the commit after it writes" % mode,
              not any("another program" in m or "gone" in m for m in status)
              and len(notes) == 1 and notes[0].startswith("new"),
              "status=%r notes=%r" % (status, notes))


# ----------------------------------------- the model's own rules, shown

def hold_text(path):
    """IX's handle on a file, taken by the check itself (P14's probe)."""
    return WINAPI.CreateFile(path, GENERIC_READ, FILE_SHARE_READ, 0, 3, 0, 0)


def listing(path):
    return sorted(os.listdir(os.path.dirname(path)))


def pres(name=None):
    return sum(1 for e in LOG if e[0] == "pre"
               and (name is None or e[1] == name))


def model_checks():
    """Each of v3.14's rules (design 14.23.8; build314 step 3) against the
    measurement it is built from, on text files and Sublime alone: a
    PdfPane row can only be as true as these."""
    def text(name, mode=None):
        path = os.path.join(folder(), name)
        view = text_tab(path)
        if mode == "read-only":
            read_only(path)
        return path, view

    def ends(label, ok, detail=""):
        check("model: " + label, ok, detail)
        for path in made:
            if os.path.exists(path):
                writable(path)
        reset()
    made = []

    # P14, in place: held writable U only; held read-only W then U.
    for mode in ("writable", "read-only"):
        path, view = text("h %s.txt" % mode, mode)
        made.append(path)
        before = listing(path)
        hold_text(path)
        menu_save(view)
        want = [("W", os.path.basename(path))] if mode == "read-only" else []
        ends("P14, a held %s file, in place: %s, the file and its folder "
             "unchanged" % (mode, "W then U" if want else "U only"),
             PROMPTS == want and BOXES == [path] and not CHANGED
             and read(path) == b"original\n" and listing(path) == before
             and view.is_dirty(), repr((PROMPTS, len(BOXES), listing(path))))
    # P14 with atomic_save true: held read-only, U and the temp file LEFT
    # (the refuted arm); held writable, U only; the unheld read-only
    # control, W then U and nothing left.
    for mode, held in (("read-only", True), ("writable", True),
                       ("read-only", False)):
        path, view = text("a %s %s.txt" % (mode, held), mode)
        made.append(path)
        before = listing(path)
        if held:
            hold_text(path)
        ATOMIC[0] = True
        menu_save(view)
        left = [n for n in listing(path) if n not in before]
        refuted = held and mode == "read-only"
        want = [] if held else [("W", os.path.basename(path))]
        ends("P14, atomic_save true, a %s %s file: %s" % (
                 "held" if held else "unheld", mode,
                 "U, no W, Sublime's temp file left beside it" if refuted
                 else "W then U, nothing left" if want else
                 "U only, nothing left"),
             PROMPTS == want and BOXES == [path]
             and read(path) == b"original\n"
             and (len(left) == 1 and left[0].startswith(".subl")
                  if refuted else not left),
             repr((PROMPTS, len(BOXES), left)))
    # P14's focus-lost close of a held file: S only, Escape ends it, three
    # saves (the close's own and two queued), no C, D or A.
    path, view = text("focus held.txt")
    hold_text(path)
    FOCUS_LOST[0] = True
    stayed = close(view, "abbrechen") == "stayed"
    ends("P14, a focus-lost close of a held file: S only, Escape ends it, "
         "three saves, the tab dirty",
         stayed and PROMPTS == [("S", "focus held.txt")] and pres() == 3
         and not BOXES and not CHANGED and view.is_dirty(),
         repr((stayed, PROMPTS, pres(), len(BOXES))))
    # 14.23.1's table: a failure at a path that does not exist, on a buffer
    # Sublime holds a file state for (the rig's own refusal, rcp (c)):
    # under a focus-lost close, D, then the Save As dialog at each next
    # queued save -- the cascade, cut at the model's cap.
    path, view = text("missing.txt")
    away = os.path.join(ROOT, "no such folder", "f.txt")
    OTHER.plant["on_pre_save"] = lambda v: v.retarget(away)
    OTHER.plant["on_post_save"] = lambda v: v.retarget(path)
    FOCUS_LOST[0] = True
    stayed = close(view, "abbrechen") == "stayed"
    dialogs = [b for b, _n in PROMPTS]
    cascade = bool(CASCADES)
    del CASCADES[:]
    ends("14.23.1, a refusal at a missing path under a focus-lost close: "
         "D, then a Save As dialog per queued save (the cascade)",
         stayed and dialogs[:2] == ["D", "A"] and dialogs.count("A") >= 3
         and cascade, repr((stayed, dialogs[:6], cascade)))
    # ... and at an existing other path (VII's folder): U, then C (P8).
    path, view = text("folder.txt")
    away = folder()
    OTHER.plant["on_pre_save"] = lambda v: v.retarget(away)
    OTHER.plant["on_post_save"] = lambda v: v.retarget(path)
    menu_save(view)
    changed = list(CHANGED)
    del CHANGED[:]
    ends("14.23.1, a refusal at an existing folder: U, then C (P8)",
         BOXES == [path] and changed == ["folder.txt"],
         repr((len(BOXES), changed)))
    # A2: a file really deleted, a focus-lost close: one D, no save.
    path, view = text("deleted.txt")
    os.remove(path)
    FOCUS_LOST[0] = True
    stayed = close(view, "abbrechen") == "stayed"
    ends("A2, a deleted file's focus-lost close: one D, no on_pre_save",
         stayed and PROMPTS == [("D", "deleted.txt")] and pres() == 0,
         repr((stayed, PROMPTS, pres())))
    # A1: input during File > Save runs after Sublime's write, before
    # on_post_save; during ctrl+s (synchronous), after on_post_text_command.
    path, view = text("async.txt")
    during(lambda: LOG.append(("input",)))
    menu_save(view)
    order = [e[0] for e in LOG]
    ends("A1, input during File > Save: after the write, before the post",
         order == ["pre", "write", "input", "post"], repr(order))
    pdf = copy_of("sync.pdf")
    view, viewer = open_tab(pdf)
    mark(viewer)                        # ctrl+s saves only over a mark
    del LOG[:]
    real = L.on_post_text_command

    def posted(v, name, args):
        LOG.append(("post_text_command",))
        return real(v, name, args)
    L.on_post_text_command = posted
    try:
        during(lambda: LOG.append(("input",)))
        ctrl_s(view)
    finally:
        del L.on_post_text_command
    order = [e[0] for e in LOG]
    ends("A1, input during ctrl+s: after on_post_text_command",
         order[-2:] == ["post_text_command", "input"]
         and order.index("post") < order.index("post_text_command"),
         repr(order))
    # R1: a close given in the gap comes after the post; the UNREAL option
    # puts it before.
    for before_post in (False, True):
        path, view = text("closed in the gap %s.txt" % before_post)
        view.buf.modified = False       # clean: the close asks nothing
        CLOSE_BEFORE_POST[0] = before_post
        close_in_gap(view)
        menu_save(view)
        order = [e[0] for e in LOG]
        want = (["pre", "close", "write", "post"] if before_post else
                ["pre", "write", "post", "close"])
        ends("R1, a close in the gap: %s" % (
                 "[UNREAL option] before the write" if before_post else
                 "after the post"), order == want and not view.valid,
             repr(order))
    # R5: his atomic_save true, a buffer with two views: one view false,
    # the file replaced (a new inode); both, written in place.
    for both in (False, True):
        path, view = text("two views %s.txt" % both)
        other = clone(view)
        ATOMIC[0] = True
        view.settings().set("atomic_save", False)
        if both:
            other.settings().set("atomic_save", False)
        inode = os.stat(path).st_ino
        menu_save(view)
        same = os.stat(path).st_ino == inode
        ends("R5, atomic_save false on %s view(s) of two: %s" % (
                 2 if both else 1, "in place" if both else "replaced"),
             same == both and read(path) == b"edited\n",
             "same inode=%s" % same)
    # R29: Overwrite is a new save; at its pre the file is still read-only,
    # Sublime clears the attribute after it, before its write. Unheld, a
    # text file's Overwrite writes at once; held, U (P14's Overwrite arm).
    for held in (False, True):
        path, view = text("overwrite %s.txt" % held, "read-only")
        made.append(path)
        if held:
            hold_text(path)
        seen = []
        OTHER.plant["on_pre_save"] = lambda v: seen.append(
            os.access(path, os.W_OK))
        W_ANSWER[0] = "overwrite"
        menu_save(view)
        cleared = os.access(path, os.W_OK)
        ends("R29, W's Overwrite (%s): a second pre and post, read-only at "
             "both pres, the attribute cleared, %s" % (
                 "held" if held else "unheld",
                 "then U" if held else "written"),
             seen == [False, False] and pres() == 2 and cleared
             and PROMPTS == [("W", os.path.basename(path))]
             and (BOXES == [path] and read(path) == b"original\n" if held
                  else not BOXES and read(path) == b"edited\n"),
             repr((seen, pres(), cleared, PROMPTS, len(BOXES))))
    # The fake _winapi: held, the DELETE check is refused (32) and
    # why_unwritable says "held"; released, both clear; ineffective, both
    # clear while held.
    for effective in (True, False):
        path, view = text("fake %s.txt" % effective)
        WINAPI.effective = effective
        handle = hold_text(path)
        try:
            WINAPI.CloseHandle(WINAPI.CreateFile(path, DELETE, 7, 0, 3, 0, 0))
            check_code = 0
        except OSError as e:
            check_code = getattr(e, "winerror", None)
        cause = savenet.why_unwritable(path)
        WINAPI.CloseHandle(handle)
        try:
            WINAPI.CloseHandle(WINAPI.CreateFile(path, DELETE, 7, 0, 3, 0, 0))
            after = 0
        except OSError as e:
            after = getattr(e, "winerror", None)
        later = savenet.why_unwritable(path)
        ends("the fake _winapi%s: held, the DELETE open %s and the cause %s; "
             "released, 0 and None" % (
                 "" if effective else ", ineffective",
                 "32" if effective else "0", "held" if effective else "None"),
             check_code == (32 if effective else 0)
             and cause == ("held" if effective else None)
             and after == 0 and later is None,
             repr((check_code, cause, after, later)))
    # A raise in a hook: printed, the listeners after it skipped, and
    # Sublime's write still comes at the buffer's name (V310-9).
    path, view = text("raised.txt")

    def raising(v):
        raise RuntimeError("planted in on_pre_save (the model's check)")
    L.on_pre_save = raising
    try:
        menu_save(view)
    finally:
        del L.on_pre_save
    raised = list(RAISED)
    del RAISED[:]
    ends("a raise in on_pre_save: printed, the listeners after it skipped, "
         "the write at the buffer's name",
         raised == [("on_pre_save", view.id())]
         and ("on_pre_save", view.id()) not in OTHER.seen
         and ("on_post_save", view.id()) in OTHER.seen
         and read(path) == b"edited\n" and not BOXES,
         repr((raised, OTHER.seen)))


# ------------------------------------------- C0a: a view being read (NO-HEX)

def being_read(name, source=FIXTURE):
    """A .pdf view while Sublime reads it, at its open or in a reopen, as
    NO-HEX (f) measured it: is_loading, dirty, read-only, size 0."""
    path = copy_of(name, source)
    buf = Buf(path, "", modified=True, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    return path, View(buf, WIN)


def read_ends(view, text):
    """Its read ends: the bytes in, clean, writable, nothing loading."""
    view.buf.text = text
    view.buf.modified = view.buf.read_only = view.buf.loading = False


def untouched_by_survivor(view):
    return not view.settings().get("pdf_pane_path") \
        and V.for_view(view) is None


@row(240)
def _():
    # C0a (design 2.10; A14). (a) An activation and a first command on a
    # view being read: no key, no line, no Viewer -- and the save guard
    # keeps its reach (d). Then the read ends as text: still not adopted.
    # Revert: the is_loading test out (keyed, and the line).
    path, view = being_read("c0a in flight.pdf")
    said = capture(lambda: (activate(view),
                            L.on_text_command(view, "move", {}),
                            sublime.drain()))
    check("row 240 (a) activated and commanded mid-read: no key, no line, no "
          "Viewer", untouched_by_survivor(view) and "open in this tab" not in
          said, repr((view.settings().get("pdf_pane_path"), said[-120:])))
    check("row 240 (d) the save guard still sees it (pdfpane_buffer: content)",
          V.pdfpane_buffer(view) == "content", V.pdfpane_buffer(view))
    read_ends(view, read(path).decode("latin-1"))
    said = capture(lambda: (activate(view), sublime.drain()))
    check("row 240 (a) its read ended as text: not adopted at the next look",
          untouched_by_survivor(view) and "open in this tab" not in said)

    # (b) A real survivor is adopted as before, once its read ends: the
    # clone of a tab closed without a hook, with the orphan's mark.
    reset()
    path, closed, orphan, heir = survivor("c0a survivor.pdf")
    heir.buf.loading = True
    activate(heir)
    L.on_text_command(heir, "move", {})
    check("row 240 (b) a survivor being read waits", untouched_by_survivor(heir))
    heir.buf.loading = False
    said = capture(lambda: activate(heir))
    held, detail = adopted_ok(heir, path, 1)
    check("row 240 (b) its read over: adopted at its next event, the mark kept",
          held, detail)

    # (b) and (c) The content route, page lines with no orphan (a plugin
    # reload emptied VIEWERS): adopted, and the line claims only what is so.
    reset()
    path = copy_of("c0a content.pdf")
    buf = Buf(path, "\n" * 70, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    view = View(buf, WIN)
    activate(view)
    check("row 240 (b) page lines being read: not adopted",
          untouched_by_survivor(view))
    buf.loading = False
    said = capture(lambda: activate(view))
    held, detail = adopted_ok(view, path, 0)
    check("row 240 (b) page lines read: adopted", held, detail)
    check("row 240 (c) the line says only that it is open here",
          "PdfPane: c0a content.pdf is open in this tab now\n" in said
          and "closed" not in said, repr(said[-160:]))


# ----------------------------------- Sublime's own view of a .pdf (the model)
# What native_probe's rows open and fail back to: Sublime's view of a PDF,
# read in an encoding, as NO-TEXTSAVE and NO-HEX measured it.

WESTERN = "Western (Windows 1252)"
HEX = "Hexadecimal"


def as_bytes_form(data):
    """A Hexadecimal buffer: 16 bytes a line, 2.5 x the file (NO-HEX (f))."""
    return "".join(data[at:at + 16].hex(" ", 2) + "\n"
                   for at in range(0, len(data), 16))


def as_text_form(data):
    """A PDF's bytes decoded as text: every CR gone (NO-TEXTSAVE (a))."""
    return re.sub("\r\n?", "\n", data.decode("latin-1"))


def buffer_form(data, encoding):
    if encoding is None:
        return data.decode("latin-1")   # the model's other buffers, as ever
    return as_bytes_form(data) if encoding == "Hexadecimal" \
        else as_text_form(data)


def sublime_holds(path, encoding=WESTERN, dirty=False, text=None):
    """A view of `path` as Sublime holds it after its read: clean, in an
    encoding, its text as NO-TEXTSAVE measured (or `text`, typed)."""
    data = read(path)
    buf = Buf(path, buffer_form(data, encoding) if text is None else text,
              modified=dirty, scratch=False)
    buf.state = ("read", path)
    buf.encoding_read = encoding
    buf.hexadecimal = encoding == HEX
    return View(buf, WIN)


def file_mark(path):
    """The file's bytes and its date."""
    return read(path), os.stat(path).st_mtime_ns


# --------------------------- an heir's pages, once (rig "Master: orphan phantoms")

def word_point(viewer, page=1):
    """A press over the first text on `page`: (x, y) in the Viewer's layout."""
    wait_for(lambda: viewer.line_boxes.get(page) is not None, 30)
    boxes = viewer.line_boxes[page]
    x_pt, y_pt = (boxes[0] + boxes[2]) / 2.0, (boxes[1] + boxes[3]) / 2.0
    layout = viewer.layout
    scale = float(layout.page_size(page)[0]) / float(layout.boxes[page].w_pt)
    return (viewer.paper_left() + x_pt * scale,
            layout.offsets()[page] + layout.chrome + y_pt * scale)


def as_seen(viewer, page, x, y):
    """Where the reader presses for that word in the view as Sublime lays it:
    each page's image as often as the buffer holds it (phantoms belong to the
    buffer), the first of them pressed."""
    copies = len(shown(viewer.view.buf)) // max(1, viewer.n_pages())
    heights = viewer.layout._page_heights()
    return x, y + (copies - 1) * sum(heights[:page])


EXPECTED = {}


def expected_mark(page=1):
    """The highlight a press on `page`'s first word makes in a tab alone."""
    if page not in EXPECTED:
        path = copy_of("alone %d.pdf" % page)
        view, viewer = open_tab(path)
        x, y = word_point(viewer, page)
        P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        wait_for(lambda: viewer.pending, 30)
        mark_made = viewer.pending[0].annot
        EXPECTED[page] = (mark_made.page, [tuple(r) for r in mark_made.rects])
        viewer.undo_mark()
        view.valid = False
        viewer.close()
        run_for(200)
    return EXPECTED[page]


def heir_once(number, road, heir, orphan, path):
    """The heir laid once: the buffer's pages n (one phantom a page, the
    fold), none of the orphan's phantoms up, and a press where the reader sees a word
    marks that word."""
    viewer = V.for_view(heir)
    n = viewer.n_pages()
    laid = len(shown(heir.buf))
    # None of the orphan's phantoms is up: its ids are gone from the buffer
    # (the set's record is Python, which Sublime never empties). And its
    # record is empty: close empties it after the erase by key, so the set
    # erases nothing by id when it is collected.
    left = [p for p in getattr(orphan.ps, "phantoms", ())
            if p.id in heir.buf.phantoms.at]
    check("row %d %s: the heir's pages laid once (%d phantoms, %d pages)"
          % (number, road, laid, n),
          laid == n and not left and not orphan.ps.phantoms,
          "laid=%d orphan's up=%d orphan's record=%d"
          % (laid, len(left), len(orphan.ps.phantoms)))
    want = expected_mark(1)
    reset_pending = list(viewer.pending)
    x, y = as_seen(viewer, 1, *word_point(viewer, 1))
    P.PdfPaneHighlightHereCommand(heir).run(None, {"x": x, "y": y - heir.y})
    wait_for(lambda: len(viewer.pending) > len(reset_pending), 30)
    run_for(200)
    made = [m.annot for m in viewer.pending if m not in reset_pending]
    got = (made[0].page, [tuple(r) for r in made[0].rects]) if made else None
    check("row %d %s: a press on a word marks that word" % (number, road),
          got == want, repr((got, want)))


@row(241)
def _():
    # The heir by 15g at its activation: Close Selected Tabs over the tab and
    # another, the clone activated. Revert: the erase through the buffer out
    # (every page laid twice, the mark a page away).
    expected_mark(1)
    reset()
    path, closed, orphan, heir = survivor("o activation.pdf", marks=False)
    activate(heir)
    held, detail = adopted_ok(heir, path, 0)
    check("row 241 adopted at its activation", held, detail)
    heir_once(241, "activation", heir, orphan, path)


@row(242)
def _():
    # The heir by the orphan's poll (_hand_on), no activation.
    expected_mark(1)
    reset()
    path, closed, orphan, heir = survivor("o poll.pdf", marks=False)
    held, detail = adopted_ok(heir, path, 0)
    check("row 242 adopted at the orphan's poll", held, detail)
    heir_once(242, "the poll", heir, orphan, path)


@row(243)
def _():
    # The heir by a save's pre (adopt(attach_now=False)), its Viewer at the
    # post, nothing else adopting first.
    expected_mark(1)
    reset()
    with no_event_adoption():
        path, closed, orphan, heir = survivor("o save.pdf", marks=False)
        dirty_without_marks(heir)
        menu_save(heir)
    settle(heir)
    check("row 243 adopted at the save's pre, attached at its post",
          heir.settings().get("pdf_pane_path") == path
          and V.for_view(heir) is not None)
    heir_once(243, "a save's pre", heir, orphan, path)


@row(244)
def _():
    # A plugin reload with an orphan pending: the old generation's shutdown
    # closes the orphan, and the new one's adoption makes the heir.
    expected_mark(1)
    reset()
    with no_event_adoption():
        path, closed, orphan, heir = survivor("o reload.pdf", marks=False)
        reloaded(244, "vouched", "314")
    activate(heir)
    held, detail = adopted_ok(heir, path, 0)
    check("row 244 adopted after the reload", held, detail)
    heir_once(244, "a reload", heir, orphan, path)


@row(245)
def _():
    # The controls, a live view's close: the hand-over (ctrl+w, Nein), and a
    # Reload of a loaded tab: once each, as at master.
    expected_mark(1)
    reset()
    path = copy_of("o handover.pdf")
    view, viewer = open_tab(path)
    heir = clone(view)
    close(view, "nein")
    sublime.drain()
    held, detail = adopted_ok(heir, path, 0)
    check("row 245 the hand-over", held, detail)
    heir_once(245, "the hand-over", heir, viewer, path)

    reset()
    path = copy_of("o reload tab.pdf")
    view, viewer = open_tab(path)
    P.PdfPaneReloadCommand(view).run(None)
    run_for(1500)
    wait_for(lambda: V.for_view(view) is not None
             and V.for_view(view).layout is not None)
    run_for(500)
    laid = len(shown(view.buf))
    check("row 245 a Reload: its pages laid once", laid
          == V.for_view(view).n_pages(), repr(laid))


@row(246)
def _():
    # Another Viewer of the same buffer, when one closes with its view gone:
    # its pages are drawn again after the buffer-wide erase. Revert: the erase
    # without the redraw (that Viewer's pages gone).
    reset()
    path = copy_of("o twin.pdf")
    view, viewer = open_tab(path)
    twin = clone(view)
    twin.settings().update({"pdf_pane": True, "pdf_pane_path": path})
    second = V.Viewer(twin, path, BACKEND)
    V.VIEWERS[twin.id()] = second
    second.start(on_error=lambda message: None)
    wait_for(lambda: second.layout is not None)
    run_for(500)
    hookless_close(view, "nein")
    viewer.close()
    run_for(300)
    check("row 246 the twin's own pages still laid after the other closed",
          len(second.ps.phantoms) == second.n_pages(),
          repr(len(second.ps.phantoms)))
    second.close()


# ------------------------------- the declined-reload rule (changed-on-disk)
#
# Rows 300-340 are D-rows of changed-on-disk/design.md (v9 amended): row
# 300 + N is DN. The save net's model, and around it the world 1.5 rests
# on, as RJ16 pre, RJ16c and RJ16e measured it (memory, "A save refused in
# on_pre_save, every route", "The same with save_on_focus_lost: true",
# "Telling a save's origin at on_pre_save"), and as v8_loop's World (M1-M8)
# models it -- here against the real code and real call stacks:
#
#   M1  a PdfPane dialog deactivates the active view; with the view's
#       save_on_focus_lost on, Sublime's own focus-loss save of it runs
#       NESTED in the dialog call (its pres before the deactivation, its
#       posts after), and the deactivation's on_deactivated_async is held:
#       the async thread waits while any plugin dialog is up (M5);
#   M2  the dialog's on_activated comes before its return;
#   M3  a refused save's U box comes after its posts, deactivates the view
#       (Sublime's own boxes do not freeze the async thread: Default's save
#       of that deactivation runs while U is up), with the setting on
#       Sublime's own focus-loss save at it, and on_activated when it goes;
#   M4  a close (with the setting on) runs its own quiet save first; S, as
#       it takes the front, deactivates the view; Escape and Ja give
#       on_activated before the close command's post hook (59/59); Ja's
#       save has its pre before the post hook, its posts after (52/52);
#   M5  timers run under every box and dialog;
#   M6  Default's SaveOnFocusLost (4213, 4215: save_on_focus_lost.py,
#       below verbatim) is an EventListener before PdfPane's in
#       all_callbacks['on_deactivated_async'] (RJ16e: 126/126); its
#       run_command('save') from the async thread waits there while the UI
#       thread runs the save (RJ16e: the async thread inside
#       View.run_command at the pre, 1704/1704);
#   M7  a tab switch deactivates the one view and activates the other; a
#       switch to another program deactivates and activates none; with the
#       setting on, Sublime's own focus-loss save comes at it (10 measured);
#   M8  with the setting off, nothing saves at a deactivation.
#
# What is not measured is said where a row uses it ("[model]").

WORLD = [False]             # the world is on (rows 300+)
ANSWERS = []                # our dialogs' answers in order: True is Reload,
#                             a callable runs while the dialog is up and
#                             answers; none left: Cancel (every ask Cancel)
ASKED = []                  # (kind, text, buffer id) of every dialog of ours
ASK_CAP = [12]              # the model's cap: a cascade stops here
FROZEN = [0]                # PdfPane dialogs up: the async thread waits
ASYNC_DUE = []              # views whose on_deactivated_async is due
SAVERS = []                 # the on_deactivated_async listeners, in order
ON = set()                  # the buffers whose views have the setting on
MAIN_REQUESTS = queues.Queue()


class SaveOnFocusLost(sublime_plugin.EventListener):
    """Default/save_on_focus_lost.py, 4213 and 4215 (read from the rig's
    copies: attack-v9/st/d4215), verbatim."""

    def on_deactivated_async(self, view):
        fname = view.file_name()

        if not fname or not view.is_dirty():
            return

        # The check for os.path.exists ensures that deleted files won't be
        # resurrected
        if view.settings().get('save_on_focus_lost') is True \
                and os.path.exists(fname):
            view.run_command('save', {'quiet': True, 'async': True})


DEFAULT_SAVER = SaveOnFocusLost()


class _AsyncThread:
    """Sublime's async thread: one real thread, so the pre reads its frames
    with sys._current_frames as in the editor. A job runs there while the UI
    thread (the probe) serves its run_command('save') requests (M6)."""

    def __init__(self):
        self.jobs = queues.Queue()
        self.busy = False           # a job runs there now: one at a time
        self.thread = threading.Thread(target=self._loop, daemon=True,
                                       name="the async thread")
        self.thread.start()

    def on_it(self):
        return threading.current_thread() is self.thread

    def _loop(self):
        while True:
            fn, done = self.jobs.get()
            try:
                fn()
            except Exception:
                traceback.print_exc()
            finally:
                done.set()

    def run(self, fn):
        """Run `fn` there, serving its saves here, until it is done."""
        done = threading.Event()
        self.busy = True
        self.jobs.put((fn, done))
        try:
            self._serve(done)
        finally:
            self.busy = False
        sublime.drain()

    def _serve(self, done):
        while not done.is_set():
            try:
                view, args, served = MAIN_REQUESTS.get(timeout=0.002)
            except queues.Empty:
                continue
            NO_DRAIN[0] = True
            try:
                save_buffer(view.buf, origin=view,
                            sync=not args.get("async"),
                            quiet=bool(args.get("quiet")))
            finally:
                NO_DRAIN[0] = False
                served.set()

    def ask_main(self, view, args):
        served = threading.Event()
        MAIN_REQUESTS.put((view, args, served))
        served.wait(60)


ASYNC = _AsyncThread()


def world_on(on=(), savers=None):
    """The world, for one row: our dialogs modelled (M1, M2), the savers in
    their order (M6), the setting on for the views of `on`."""
    WORLD[0] = True
    sublime.ok_cancel_dialog = world_dialog
    sublime.error_message = lambda text: world_dialog(text, kind="error")
    SAVERS[:] = savers if savers is not None else [DEFAULT_SAVER, L]
    sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
        s for s in SAVERS if isinstance(s, sublime_plugin.EventListener)]
    ON.clear()
    for view in on:
        setting_on(view)
    # PdfPane's own async handler has run once (an activation's): the
    # thread (b) reads is known.
    ASYNC.run(V.note_async_thread)
    V.settings().set("reload_on_change", False)


def world_off():
    WORLD[0] = False
    sublime.ok_cancel_dialog = _STUB_DIALOG
    sublime.error_message = _STUB_ERROR
    del SAVERS[:]
    sublime_plugin.all_callbacks["on_deactivated_async"][:] = []
    for queue_ in (ANSWERS, ASKED, ASYNC_DUE):
        del queue_[:]
    ON.clear()
    FROZEN[0] = 0
    ASK_CAP[0] = 12
    V.settings().erase("reload_on_change")
    V.ASKS.__init__()
    V.DEACTIVATIONS.__init__()


_STUB_DIALOG = sublime.ok_cancel_dialog
_STUB_ERROR = sublime.error_message


def setting_on(view):
    ON.add(view.buf.bid)
    for other in view.buf.live():
        other.settings().set("save_on_focus_lost", True)


def world_deactivate(view):
    """on_deactivated, and its on_deactivated_async due (M1, M7)."""
    hook(view, "on_deactivated")
    ASYNC_DUE.append(view)


def world_activate(view):
    view.win.active = view
    hook(view, "on_activated")


def run_async():
    """The due on_deactivated_async events, in order, each dispatched to
    the savers in their order (M6), unless a dialog of ours is up (M5)."""
    # One async thread: an event waits while it is in a handler (a saver's
    # run_command waits there for the save the UI thread serves).
    while ASYNC_DUE and not FROZEN[0] and not ASYNC.busy:
        view = ASYNC_DUE.pop(0)

        def dispatch(view=view):
            for saver in list(SAVERS):
                if isinstance(saver, sublime_plugin.ViewEventListener):
                    if saver.view is view:
                        saver.on_deactivated_async()
                else:
                    saver.on_deactivated_async(view)
        ASYNC.run(dispatch)
        sublime.drain()


def world_settle():
    """The editor idle: timers, the async thread's due events, and again,
    until nothing is left to run."""
    for _ in range(200):
        sublime.drain()
        run_async()
        if not sublime._pending and not ASYNC_DUE or FROZEN[0]:
            break


def world_dialog(text, ok_title="", title="", kind="ok_cancel"):
    """A PdfPane dialog (they all come through pdfpane_modal), as measured:
    M1 its box deactivates the active view, with the setting on Sublime's
    own focus-loss save nested in the call; M5 timers run under it; M2
    on_activated before the return. Answered from ANSWERS, else Cancel."""
    view = WIN.active
    # The buffer the dialog is about: the innermost modal's (pdfpane_modal
    # entered it before calling here).
    about = V.ASKS.modals[-1][0] if V.ASKS.modals else None
    ASKED.append((kind, text, about))
    if len(ASKED) > ASK_CAP[0]:
        return False
    FROZEN[0] += 1
    try:
        if view is not None:
            if view.buf.bid in ON and view.is_dirty() and view.file_name():
                save_buffer(view.buf, origin=view, quiet=True,
                            after_first_pre=lambda: world_deactivate(view))
            else:
                world_deactivate(view)
        sublime.drain()                 # M5
        answer = ANSWERS.pop(0) if ANSWERS else False
        if callable(answer):
            answer = answer()
        if view is not None and view.valid:
            world_activate(view)        # M2
        return answer
    finally:
        FROZEN[0] -= 1


def world_box(view, box="U"):
    """A box of Sublime's (M3): it deactivates the active view, whichever
    buffer its save was; with that view's setting on, Sublime's own
    focus-loss save of it (his); timers and the async thread run under it
    (Default's save of its deactivation); and its closing activates the
    view again."""
    BOX_LOG.append(box)
    view = view.win.active if view.win.active is not None else view
    world_deactivate(view)
    if view.buf.bid in ON and view.is_dirty() and view.file_name():
        save_buffer(view.buf, origin=view, quiet=True)
    sublime.drain()
    run_async()
    if view.valid:
        world_activate(view)


BOX_LOG = []                # the boxes of Sublime's the world raised


def refused_asks():
    """The asks after a refused save shown, by buffer id."""
    return [about for kind, text, about in ASKED
            if kind == "ok_cancel" and "were not saved into it" in text
            or "the copy was not made" in text]


def replaced(path, source=None):
    """Another program writes the PDF (a build): a new file of another size,
    a later mtime. No watcher of the model's: the world is the rule's."""
    with open(source or SMALL, "rb") as fh:
        data = fh.read()
    stamp = os.path.getmtime(path) + 30
    temp = path + ".new"
    with open(temp, "wb") as fh:
        fh.write(data)
    os.utime(temp, (stamp, stamp))
    os.replace(temp, path)


def declined_tab(name="thesis.pdf", win=None, marked=True):
    """A PdfPane tab, marked, whose PDF another program then replaced: the
    declined state, decided by poll's tick (B: the tab asks first, on its
    marks -- F1's asks_first)."""
    path = copy_of(name)
    view, viewer = open_tab(path, win=win)
    if marked:
        mark(viewer)
    world_activate(view)
    replaced(path)
    tick(viewer)
    return path, view, viewer


def tick(viewer):
    """Poll's tick, due now, and the decide it posts."""
    viewer.last_stat = 0.0
    viewer.poll()
    sublime.drain()


def world_close(view, answer, command="close"):
    """ctrl+w ("close"), the tab's x or a middle click (None: no command
    hook), on a dirty tab, as M4 has it: the close's own quiet save first
    with the setting on, then S. "esc": the close stays; "ja": its save."""
    win = view.win
    if command:
        L.on_window_command(win, command, {})
    if view.buf.bid in ON:
        # [model] The close's own quiet save, its record's callback still
        # queued when S takes the front: the premise of the x and the
        # middle click (design 1.5; RJ16d checks it).
        NO_DRAIN[0] = True
        try:
            save_buffer(view.buf, origin=view, quiet=True)
        finally:
            NO_DRAIN[0] = False
    BOX_LOG.append("S")
    world_deactivate(view)                  # S takes the front
    if view.buf.bid in ON:
        save_buffer(view.buf, origin=view, quiet=True)   # Sublime's own
    sublime.drain()
    run_async()                             # Default's save under S
    world_activate(view)                    # S answered: on_activated first
    if answer == "ja":
        save_buffer(view.buf, origin=view, after_first_pre=(
            lambda: L.on_post_window_command(win, command, {}))
            if command else None)
    elif command:
        L.on_post_window_command(win, command, {})
    world_settle()


def world_menu_save(view):
    save_buffer(view.buf, origin=view)
    world_settle()


def world_tab_switch(view, other):
    world_deactivate(view)
    world_activate(other)
    world_settle()


def world_app_switch(view, back=True):
    """Another program takes the front (the rig's stand-in): no
    activation; with the setting on, Sublime's own focus-loss save (M7).
    `back`: and he comes back."""
    if view.buf.bid in ON and view.is_dirty():
        save_buffer(view.buf, origin=view, quiet=True,
                    after_first_pre=lambda: world_deactivate(view))
    else:
        world_deactivate(view)
    world_settle()
    if back:
        world_activate(view)
        world_settle()


def world_build(win, views):
    """ctrl+b with save_all_on_build: every dirty buffer saved, each its
    own U when refused; the build runs."""
    L.on_window_command(win, "build", {})
    for view in views:
        if view.buf.dirty():
            save_buffer(view.buf, origin=view)
    L.on_post_window_command(win, "build", {})
    world_settle()


def world_ctrl_s(view, save_as=False):
    """ctrl+s (ctrl+shift+s): the keymap's choice -- in the declined state
    pdf_pane_save_ask, before anything starts (1.2); else ctrl_s."""
    if view.settings().get("pdf_pane_disk_changed"):
        args = {"as": True} if save_as else {}
        L.on_text_command(view, "pdf_pane_save_ask", args)
        in_command(P.PdfPaneSaveAskCommand(view).run, None, **args)
        L.on_post_text_command(view, "pdf_pane_save_ask", args)
    else:
        ctrl_s(view)
    world_settle()


def asks_line(view):
    return view.get_status("pdfpane_disk")


def counting_reloads(viewer):
    """viewer.reload, counted."""
    calls = []
    real = viewer.reload

    def counted():
        calls.append(viewer.disk[0])
        return real()
    viewer.reload = counted
    return calls


@row(306)
def _():
    """D6 (rV1 row 8): a build lands and the flush runs before poll's tick:
    the save's one check refuses, nothing is written, the marks stay
    pending; the ask's callback finds the file not the claim, decides
    first, then asks; its Reload reads the new file."""
    world_on()
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    world_activate(view)
    replaced(path)
    before = read(path)
    ANSWERS.append(True)
    ctrl_s(view)                        # still claimed: ctrl+s's own save
    world_settle()
    check("row 306 (D6): refused before writing -- the file as the build "
          "left it", read(path) == before)
    check("row 306 (D6): the marks pending", unwritten(view) == 1,
          repr(unwritten(view)))
    check("row 306 (D6): the save line says why",
          "changed on disk since this tab read it" in line(view),
          repr(line(view)))
    check("row 306 (D6): one ask, after decide made the state changed",
          len(refused_asks()) == 1, repr(ASKED))
    wait_for(lambda: viewer.claim == V.file_state(path)
             and viewer.disk[0] == "claimed")
    check("row 306 (D6): its Reload read the new file, the marks pending",
          viewer.claim == V.file_state(path) and unwritten(view) == 1
          and viewer.n_pages() == len(REAL.geometry(SMALL)),
          repr((viewer.disk, viewer.n_pages())))


@row(307)
def _():
    """D7, tF7: a Save As after an outside change is refused and its target
    not created; a normal Save As (reload off) claims its target, with no
    reload and no line."""
    world_on()
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    world_activate(view)
    replaced(path)
    target = os.path.join(folder(), "the copy.pdf")
    save_as(view, target)
    world_settle()
    check("row 307 (D7): the Save As after the change refused, its target "
          "not created", not os.path.exists(target) and unwritten(view) == 1,
          repr(os.path.exists(target)))
    check("row 307 (D7): its ask says Save As's text",
          any("the copy was not made" in text for _k, text, _b in ASKED),
          repr(ASKED))
    check("row 307 (D7): its save line names the PDF that changed, not the "
          "target", line(view).startswith("PdfPane: thesis.pdf changed on "
                                          "disk since this tab read it"),
          repr(line(view)))
    del ASKED[:]
    path2 = copy_of("other.pdf")
    view2, viewer2 = open_tab(path2)
    mark(viewer2)
    world_activate(view2)
    reloads_ = counting_reloads(viewer2)
    target2 = os.path.join(folder(), "a copy.pdf")
    save_as(view2, target2)
    for _ in range(4):
        tick(viewer2)
    run_for(1500)
    check("row 307 (D7): a normal Save As claims its target: claimed, no "
          "reload, no line, no ask",
          viewer2.path == target2 and viewer2.disk[0] == "claimed"
          and viewer2.claim == V.file_state(target2) and not reloads_
          and not asks_line(view2) and not ASKED,
          repr((viewer2.path == target2, viewer2.disk, reloads_,
                asks_line(view2), ASKED)))


@row(308)
def _():
    """D8, vF6: mutool fails because another program changed the file
    during its run: a stat once more finds it is not the claim, and the
    reason is "changed"."""
    world_on()
    path = copy_of("thesis.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    world_activate(view)
    BACKEND.during_write = lambda pdf: replaced(pdf)
    BACKEND.write_fails = R.RendererError("mutool: the file changed (the "
                                          "probe)")
    world_menu_save(view)
    BACKEND.during_write = None
    BACKEND.write_fails = None
    reason = (view.settings().get("pdf_pane_save_reason") or [None])[0]
    check("row 308 (D8): the failed write's reason is changed",
          reason == "changed", repr(reason))


@row(322)
def _():
    """D22, Q8: every save route in the declined state asks, one record per
    refused save, each its own (two PDFs in one build: two asks); a clone's
    and a twin's pres in one save: one; none for a closed view, none while a
    save of the buffer is open; the pre-write race: decide, then the ask.
    Every ask answered Cancel."""
    world_on()

    def fresh(name, on=False):
        path, view, viewer = declined_tab(name)
        if on:
            setting_on(view)
        check("row 322 (D22): %s is declined" % name,
              viewer.disk[0] == "changed", repr(viewer.disk))
        del ASKED[:]
        return path, view, viewer

    def asked(label, want, about=None):
        got = refused_asks()
        check("row 322 (D22): %s -- %d ask(s)" % (label, want),
              len(got) == want and (about is None or set(got) == about),
              repr(got))
        del ASKED[:]

    _p, view, _v = fresh("menu.pdf")
    world_menu_save(view)
    asked("File > Save", 1)
    target = os.path.join(folder(), "save as.pdf")
    save_as(view, target)
    world_settle()
    asked("Save As", 1)
    _p, view, _v = fresh("all.pdf")
    close_all(view.win, "save_all")
    world_settle()
    asked("Save All", 1)
    _p, view, _v = fresh("build.pdf")
    world_build(view.win, [view])
    asked("a build's save", 1)
    _p, view, _v = fresh("close.pdf")
    world_close(view, "ja")
    asked("a close's Save (ctrl+w, Ja)", 1)
    check("row 322 (D22): the close stayed", view.valid)
    _p, view, viewer = fresh("clone.pdf")
    other = clone(view)
    V.y_everywhere(other)
    world_activate(other)
    world_menu_save(other)
    asked("a clone's save, two pres in one save", 1)
    _p, view, _v = fresh("plugin.pdf")
    view.run_command("save")            # another plugin's: no hook
    world_settle()
    asked("another plugin's save", 1)
    _p, view, _v = fresh("focus.pdf", on=True)
    text = text_tab(copy_of("notes.txt"))
    world_tab_switch(view, text)
    asked("a focus-lost save (Default's, a tab switch away)", 1)
    world_activate(view)
    world_settle()
    a_path, a, _va = fresh("a.pdf")
    b_path, b, _vb = fresh("b.pdf")
    world_build(a.win, [a, b])
    asked("two declined PDFs in one build", 2, {a.buffer_id(),
                                                b.buffer_id()})
    # Two refused saves whose posts both come before the first callback
    # runs: each its own record (V10).
    a_path, a, _va = fresh("a2.pdf")
    b_path, b, _vb = fresh("b2.pdf")
    NO_DRAIN[0] = True
    try:
        save_buffer(a.buf, origin=a, quiet=True)
        save_buffer(b.buf, origin=b, quiet=True)
    finally:
        NO_DRAIN[0] = False
    world_settle()
    asked("two posts before either callback", 2, {a.buffer_id(),
                                                  b.buffer_id()})
    # None for a closed view: the tab closes before the callback runs.
    _p, view, _v = fresh("closed.pdf")

    def goes():
        view.win.views_.remove(view)
        view.buf.views.remove(view)
        view.valid = False
    AFTER_POST.append(goes)             # after its posts, before the timers
    save_buffer(view.buf, origin=view, quiet=True)
    world_settle()
    asked("a view closed before its callback", 0)
    # None while a save of the buffer is open: its posted callback finds
    # the save's record, and waits.
    _p, view, viewer = fresh("open.pdf")
    held = {}

    def inside():
        # A save of the buffer opens again before the callback runs.
        V.SAVES[view.buffer_id()] = P._Gap()
        sublime.drain()
        held["shown"] = len(refused_asks())
        del V.SAVES[view.buffer_id()]
    AFTER_POST.append(inside)
    save_buffer(view.buf, origin=view, quiet=True)
    check("row 322 (D22): no ask while a save of the buffer is open",
          held["shown"] == 0, repr(held))
    del ASKED[:]


@row(324)
def _():
    """D24, V4, W6, W7: the ask's answer asks its guards again. Answered
    Reload after (a) the tab closed, (b) a palette Reload, finished and
    still reading, (c) a build began writing, (d) our own save moved
    claim_gen: (a), (b), (d) do nothing; (c) gives the line and no reload.
    And the callback shows only in changed."""
    world_on()

    def arm(name, while_up, want_reload, want_line=False):
        path, view, viewer = declined_tab(name)
        calls = counting_reloads(viewer)

        def answer():
            while_up(path, view, viewer)
            return True
        ANSWERS.append(answer)
        world_menu_save(view)
        shown = len(refused_asks())
        check("row 324 (D24): %s -- shown once" % name, shown == 1,
              repr(ASKED))
        check("row 324 (D24): %s -- %s" % (
            name, "reloads" if want_reload else "no reload by the answer"),
            bool(calls) == want_reload, repr(calls))
        if want_line:
            # The writing tier's line (EOF 2): the answer's decide moved
            # the tab to WRITING (row 9909).
            check("row 324 (D24): %s -- the writing line" % name,
                  view.get_status("pdfpane_sync")
                  == V.declined.writing_line(path, "writing"),
                  repr(view.get_status("pdfpane_sync")))
        del ASKED[:]
        return path, view, viewer

    def closes(path, view, viewer):
        hookless_close(view, "nein")

    def palette_reload(path, view, viewer):
        viewer.reload()
        wait_for(lambda: viewer.disk[0] == "claimed")

    def still_reading(path, view, viewer):
        BACKEND.gate.clear()
        viewer.reload()

    def writing(path, view, viewer):
        with open(path, "rb") as fh:
            data = fh.read()
        with open(path, "wb") as fh:
            fh.write(data[:len(data) // 2])

    def saved(path, view, viewer):
        # The file put back, poll's tick claims it again, and his own save
        # writes: claim_gen moves.
        shutil.copy(FIXTURE, path)
        os.utime(path, ns=(viewer.claim[0], viewer.claim[0]))
        tick(viewer)
        L.on_text_command(view, "pdf_pane_refuse_save", {})
        in_command(P.PdfPaneRefuseSaveCommand(view).run, None)
        sublime.drain()

    def reloaded_and_changed(path, view, viewer):
        # A palette Reload, then another build: changed again, on a new
        # claim_gen -- the record's claim is gone (W7).
        viewer.reload()
        wait_for(lambda: viewer.disk[0] == "claimed")
        replaced(path, FIXTURE)
        tick(viewer)

    arm("closed.pdf", closes, False)
    _p, _view, viewer = arm("again.pdf", reloaded_and_changed, True)
    check("row 324 (D24): (d') the answer about an old claim_gen did not "
          "reload the newer change", viewer.disk[0] == "changed",
          repr(viewer.disk))
    _p, _view, viewer = arm("palette.pdf", palette_reload, True)
    check("row 324 (D24): (b) the palette's Reload only, the answer's none",
          True)
    _p, _view, viewer = arm("reading.pdf", still_reading, True)
    BACKEND.gate.set()
    wait_for(lambda: viewer.disk[0] == "claimed")
    arm("writing.pdf", writing, False, want_line=True)
    _p, view, viewer = arm("saved.pdf", saved, False)
    # The callback shows only in changed: a put-back before it runs.
    path, view, viewer = declined_tab("putback.pdf")
    del ASKED[:]

    def put_back():
        # Between the refused write and its posts (A1), poll's decide of
        # the file put back: claimed again.
        shutil.copy(FIXTURE, path)
        os.utime(path, ns=(viewer.claim[0], viewer.claim[0]))
        tick(viewer)
    during(put_back)
    save_buffer(view.buf, origin=view)
    world_settle()
    check("row 324 (D24): the callback shows nothing once the file is the "
          "claim again", not refused_asks(), repr(ASKED))


def cancel_all_runs(steps, on, label, want, savers=None):
    """A user action in the declined state, every ask answered Cancel, the
    asks after a refused save counted per action (D26's oracle: one per
    refused save of his, two for two PDFs)."""
    reset()                             # each action on its own tab
    world_on(savers=savers)
    path, view, viewer = declined_tab("loop.pdf")
    if on:
        setting_on(view)
    del ASKED[:]
    del BOX_LOG[:]
    got = []
    for step in steps:
        step(view)
        got.append(len(refused_asks()))
        del ASKED[:]
    check("row 326 (D26): %s, setting %s -- asks %s" % (
        label, "on" if on else "off", want), got == want, repr(got))
    return view, viewer


@row(326)
def _():
    """D26 (W1, F1, F2, F6): the cascade our own ask causes is dropped, read
    from the stacks at the pre; every refused save of his asks once. On
    v8_loop's links (M1-M8), setting on and off, every ask Cancel, then
    File > Save again at once."""
    for on in (False, True):
        cancel_all_runs([world_menu_save, world_menu_save], on,
                        "File > Save, Cancel, File > Save again", [1, 1])

        def save_all(view):
            close_all(view.win, "save_all")
            world_settle()
        cancel_all_runs([save_all], on, "Save All", [1])

        def clone_save(view):
            other = clone(view)
            V.y_everywhere(other)
            if on:
                setting_on(other)
            world_activate(other)
            world_menu_save(other)
        cancel_all_runs([clone_save], on, "a clone's File > Save", [1])

        def close_ja(view):
            world_close(view, "ja")
        cancel_all_runs([close_ja], on, "ctrl+w, Ja", [1])
        # Two declined PDFs in one build: two asks, one after the other.
        reset()
        world_on()
        _pa, a, _va = declined_tab("a.pdf")
        _pb, b, _vb = declined_tab("b.pdf")
        if on:
            setting_on(a)
            setting_on(b)
        world_activate(a)
        del ASKED[:]
        world_build(a.win, [a, b])
        got = refused_asks()
        # With the setting on, R28: the ask about B, shown while A is the
        # active view, makes Sublime save A as our box takes the focus --
        # another buffer, his: one more ask, about A, and then quiet.
        want = [a.buffer_id(), b.buffer_id()] + ([a.buffer_id()] if on
                                                  else [])
        check("row 326 (D26): ctrl+b over two declined PDFs, setting %s -- "
              "%s" % ("on" if on else "off", "A, B, then R28's A" if on
                      else "two asks, one each"), got == want,
              repr((got, want)))
        # F2's sources: the find panel's host line spliced in every pre.
        reset()
        world_on()
        _p, view, viewer = declined_tab("found.pdf")
        if on:
            setting_on(view)
        lay_host(view, viewer, "word")
        del ASKED[:]
        world_menu_save(view)
        check("row 326 (D26): with the find's host line laid, setting %s -- "
              "one ask" % ("on" if on else "off"), len(refused_asks()) == 1,
              repr(ASKED))


@row(327)
def _():
    """D27 (W2, F3, F4): setting on; ctrl+w, the tab's x and a middle
    click, S answered Escape and Ja: no ask before or while S is up;
    Escape: one ask after S; Ja: one ask."""
    for command, label in (("close", "ctrl+w"), (None, "the tab's x"),
                           (None, "a middle click")):
        for answer in ("esc", "ja"):
            world_on()
            _p, view, viewer = declined_tab("close.pdf")
            setting_on(view)
            del ASKED[:]
            del BOX_LOG[:]
            order = []
            real_dialog = sublime.ok_cancel_dialog

            def dialog(text, *args, **kwargs):
                order.append(("ask", list(BOX_LOG)))
                return real_dialog(text, *args, **kwargs)
            sublime.ok_cancel_dialog = dialog
            world_close(view, answer, command)
            asks = refused_asks()
            check("row 327 (D27): %s, S %s -- one ask, after S" % (
                label, answer), len(asks) == 1
                and all("S" in boxes for _a, boxes in order), repr(order))
            check("row 327 (D27): %s, S %s -- the close stayed" % (
                label, answer), view.valid)


@row(328)
def _():
    """D28 (W3): setting on; a switch to another program: no ask while away;
    one at the return's on_activated; two switches away, one ask."""
    for switches in (1, 2):
        world_on()
        _p, view, viewer = declined_tab("away.pdf")
        setting_on(view)
        del ASKED[:]
        for _ in range(switches):
            world_app_switch(view, back=False)
        away = len(refused_asks())
        world_activate(view)
        world_settle()
        check("row 328 (D28): %d switch(es) away -- none while away, one at "
              "the return" % switches,
              away == 0 and len(refused_asks()) == 1, repr((away, ASKED)))


@row(329)
def _():
    """D29 (W8, W9, F5): two pending records are shown one at a time, the
    second at the first call's return; a U box inside our first call holds
    nothing up; the synchronous ctrl+s's pre-write race asks only after its
    U closes."""
    world_on()
    _pa, a, _va = declined_tab("a.pdf")
    _pb, b, _vb = declined_tab("b.pdf")
    del ASKED[:]
    world_deactivate(WIN.active)        # another program in front
    save_buffer(a.buf, origin=a, quiet=True)
    save_buffer(b.buf, origin=b, quiet=True)
    sublime.drain()
    check("row 329 (D29): two records pending while away",
          len(V.ASKS.pending) == 2 and not refused_asks(),
          repr(V.ASKS.pending))
    order = []
    real_dialog = sublime.ok_cancel_dialog

    def dialog(text, *args, **kwargs):
        order.append(("in", WIN.active.buffer_id() if WIN.active else None))
        try:
            return real_dialog(text, *args, **kwargs)
        finally:
            order.append(("out",))
    sublime.ok_cancel_dialog = dialog
    world_activate(a)
    world_settle()
    nested = [i for i in range(1, len(order)) if order[i][0] == "in"
              and order[i - 1][0] == "in"]
    check("row 329 (D29): both asked, one after the other, never stacked",
          len(refused_asks()) == 2 and not nested, repr(order))
    sublime.ok_cancel_dialog = real_dialog
    # The race: ctrl+s in claimed, the build landed: U, then the ask.
    world_on()
    path = copy_of("race.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    world_activate(view)
    replaced(path)
    del ASKED[:]
    del BOX_LOG[:]
    seen = []

    def dialog2(text, *args, **kwargs):
        seen.append(list(BOX_LOG))
        return real_dialog(text, *args, **kwargs)
    sublime.ok_cancel_dialog = dialog2
    ctrl_s(view)
    world_settle()
    check("row 329 (D29): the race's ask only after its U", seen == [["U"]],
          repr(seen))


@row(331)
def _():
    """D31 (W5): a declined tab with no marks, File > Save: master's
    markless save -- diverted, no U, no ask."""
    world_on()
    path, view, viewer = declined_tab("bare.pdf", marked=False)
    view.buf.modified = True            # dirty with nothing to write
    view.buf.scratch = False
    del ASKED[:]
    del BOX_LOG[:]
    world_menu_save(view)
    check("row 331 (D31): no marks -- no U, no ask",
          "U" not in BOX_LOG and not refused_asks(), repr((BOX_LOG, ASKED)))


@row(332)
def _():
    """D32 (F8): a close scope whose window closes without its post hook
    ends at on_pre_close_window; a record in another window is shown."""
    world_on()
    other_win = Win()
    _pa, a, _va = declined_tab("here.pdf")
    _pb, b, _vb = declined_tab("there.pdf", win=other_win)
    # A scope open in A's window: a record in B's window is shown.
    L.on_window_command(a.win, "close", {})
    del ASKED[:]
    world_activate(b)
    save_buffer(b.buf, origin=b, quiet=True)
    world_settle()
    check("row 332 (D32): a scope open in another window holds nothing here",
          refused_asks() == [b.buffer_id()], repr(ASKED))
    L.on_post_window_command(a.win, "close", {})
    # A's window closes with its scope open (no post hook): it ends there,
    # and A's own record is shown.
    L.on_window_command(a.win, "close_window", {})
    L.on_pre_close_window(a.win)
    del ASKED[:]
    world_activate(a)
    save_buffer(a.buf, origin=a, quiet=True)
    world_settle()
    check("row 332 (D32): the scope ended at the window's closing",
          refused_asks() == [a.buffer_id()], repr(ASKED))


@row(333)
def _():
    """D33, V9-1 (a) amended: a pre under the pdfpane_modal marker of
    buffer X -- (i) of X, setting on: ours; (ii) of another buffer B,
    setting on: his, pending, shown after the return; (iii) of X, setting
    off: absorbed under a Reload ask; (iv) the marker of a reloaded module
    (the same names, new code objects): ours; (v) under another plugin's
    dialog: his."""
    world_on()
    _px, x, vx = declined_tab("x.pdf")
    _pb, b, vb = declined_tab("b.pdf")
    setting_on(x)
    setting_on(b)
    world_activate(x)
    del ASKED[:]
    world_menu_save(x)                  # (i): the nested save is ours
    check("row 333 (D33): (i) X's own nested save, setting on, is dropped",
          refused_asks() == [x.buffer_id()], repr(ASKED))
    del ASKED[:]

    def b_saves():
        save_buffer(b.buf, origin=b)    # (ii) his File > Save of B
        return False
    ANSWERS.append(b_saves)
    nesting = []
    real_dialog = sublime.ok_cancel_dialog

    def dialog(text, *args, **kwargs):
        nesting.append(FROZEN[0])
        return real_dialog(text, *args, **kwargs)
    sublime.ok_cancel_dialog = dialog
    world_menu_save(x)
    sublime.ok_cancel_dialog = real_dialog
    # X stays the active view here, so B's ask -- another buffer's -- makes
    # Sublime save X as it takes the focus: R28's one more ask, about X.
    check("row 333 (D33): (ii) B's save during the ask about X asks after "
          "it, never stacked (then R28's X)",
          refused_asks() == [x.buffer_id(), b.buffer_id(), x.buffer_id()]
          and not any(nesting), repr(([a for _k, _t, a in ASKED], nesting)))
    del ASKED[:]
    # (iii) setting off: X's own save during its Reload ask is absorbed.
    world_on()
    _px, x3, _v3 = declined_tab("x3.pdf")
    world_activate(x3)
    del ASKED[:]

    def x_saves():
        save_buffer(x3.buf, origin=x3)
        return False
    ANSWERS.append(x_saves)
    world_menu_save(x3)
    check("row 333 (D33): (iii) setting off, X's save during its Reload "
          "ask is absorbed", refused_asks() == [x3.buffer_id()],
          repr(ASKED))
    del ASKED[:]

    def x_saves_cancel():
        save_buffer(x3.buf, origin=x3)
        return False                    # Discard cancelled: marks kept
    ANSWERS.append(x_saves_cancel)
    in_command(P.PdfPaneDropPendingCommand(x3).run, None)
    world_settle()
    check("row 333 (D33): (iii) setting off, X's save during Discard is "
          "pending, asked after it", refused_asks() == [x3.buffer_id()],
          repr(ASKED))
    del ASKED[:]
    # (iv) a marker of another generation's module: a frame named
    # pdfpane_modal in a module named ...core.viewer, new code objects.
    old = types.ModuleType(V.__name__)
    exec(compile("def pdfpane_modal(about_buffer, fn, *args):\n"
                 "    return fn(*args)\n", "<old viewer>", "exec"),
         old.__dict__)
    world_on()
    _p4, x4, _v4 = declined_tab("x4.pdf")
    setting_on(x4)
    world_activate(x4)
    gap_ours = []
    real_cause = V.save_cause

    def cause(view, ours_class):
        answer = real_cause(view, ours_class)
        gap_ours.append(answer)
        return answer
    V.save_cause = cause
    try:
        old.pdfpane_modal(x4.buffer_id(), lambda: L.on_pre_save(x4))
        L.on_post_save(x4)
    finally:
        V.save_cause = real_cause
    check("row 333 (D33): (iv) a reloaded module's marker is ours",
          gap_ours == [True], repr(gap_ours))
    # (v) another plugin's dialog with the same function name elsewhere.
    foreign = types.ModuleType("SomePackage.dialogs")
    exec(compile("def pdfpane_modal(about_buffer, fn, *args):\n"
                 "    return fn(*args)\n", "<foreign>", "exec"),
         foreign.__dict__)
    gap_ours[:] = []
    V.save_cause = cause
    try:
        foreign.pdfpane_modal(x4.buffer_id(), lambda: L.on_pre_save(x4))
        L.on_post_save(x4)
    finally:
        V.save_cause = real_cause
    check("row 333 (D33): (v) under another plugin's dialog: his",
          gap_ours == [False], repr(gap_ours))
    world_settle()


class _UserSaver(sublime_plugin.EventListener):
    """A focus-lost saver in Packages/User, loaded after PdfPane, through a
    wrapper (V9-2), quiet as Default's (a loud one would raise U at every
    deactivation, and U's own deactivation would save again: a loop of its
    own, whatever PdfPane does)."""

    def on_deactivated_async(self, view):
        self.save(view)

    def save(self, view):
        if view.is_dirty() and view.file_name():
            view.run_command("save", {"quiet": True, "async": True})


class _VelSaver(sublime_plugin.ViewEventListener):
    """A ViewEventListener saver: always after every EventListener."""

    def on_deactivated_async(self):
        if self.view.is_dirty() and self.view.file_name():
            self.view.run_command("save", {"quiet": True, "async": True})


@row(334)
def _():
    """D34, V9-2 (b) amended: a saver before PdfPane, after it (a User/
    saver through a wrapper), a ViewEventListener: one ask each, every ask
    Cancel, and the next save of his asks; a deactivation of his answered
    by the saver: his; a clone's view in the run_command frame: ours by
    buffer."""
    for label, make in (
            ("Default's, before PdfPane", lambda view: [DEFAULT_SAVER, L]),
            ("a User/ saver after PdfPane", lambda view: [L, _UserSaver()]),
            ("a ViewEventListener", lambda view: [L, _VelSaver(view)])):
        world_on()
        _p, view, viewer = declined_tab("saver.pdf")
        setting_on(view) if "Default" in label else None
        world_on(savers=make(view))
        if "Default" in label:
            setting_on(view)
        world_activate(view)
        del ASKED[:]
        world_menu_save(view)
        first = len(refused_asks())
        del ASKED[:]
        text = text_tab(copy_of("t.txt"))
        world_tab_switch(view, text)     # his own switch away: his
        his = len(refused_asks())
        check("row 334 (D34): %s -- one ask, Cancel sticks, his switch asks "
              "once" % label, first == 1 and his == 1, repr((first, his)))


@row(335)
def _():
    """D35 (V8-1): setting off; Cancel; File > Save again at once, with
    on_deactivated_async delivered for every deactivation and Default
    saving nothing: the second Save asks."""
    world_on()
    _p, view, viewer = declined_tab("off.pdf")
    del ASKED[:]
    world_menu_save(view)
    world_menu_save(view)
    check("row 335 (D35): both saves ask", len(refused_asks()) == 2,
          repr(ASKED))


@row(336)
def _():
    """D36 (V8-5): the dialog, complete_on_disk and reload() each raising
    inside the ask: no modal left out, pending records released, the next
    refused save asks."""
    for where in ("dialog", "complete_on_disk", "reload"):
        world_on()
        _p, view, viewer = declined_tab("raise.pdf")
        del ASKED[:]
        undo = []
        if where == "dialog":
            def boom():
                raise RuntimeError("the dialog raised (the probe)")
            ANSWERS.append(boom)
        else:
            ANSWERS.append(True)
            owner = V if where == "complete_on_disk" else viewer
            real = getattr(owner, where)

            def raising(*args, **kwargs):
                raise RuntimeError("%s raised (the probe)" % where)
            setattr(owner, where, raising)
            undo.append((owner, where, real))
        try:
            world_menu_save(view)
        except RuntimeError:
            pass
        world_settle()
        for owner, name, real in undo:
            setattr(owner, name, real)
        del ASKED[:]
        world_menu_save(view)
        check("row 336 (D36): %s raised -- no modal out, the next refused "
              "save asks" % where,
              not V.ASKS.modal_out() and len(refused_asks()) == 1,
              repr((V.ASKS.modals, ASKED)))


@row(337)
def _():
    """D37 (V8-6, V8-8): a view closed with entries in its FIFO: gone at
    on_close; a record whose view closes while a clone of its buffer
    lives: shown in the clone."""
    world_on()
    _p, view, viewer = declined_tab("fifo.pdf")
    V.DEACTIVATIONS.push(view.id(), True)
    L.on_close(view)
    check("row 337 (D37): the FIFO gone at on_close",
          view.id() not in V.DEACTIVATIONS.views())
    # A record whose view closes while another view of its buffer lives:
    # per buffer, shown there (the guard is "a live view of the buffer").
    world_on()
    _p, view, viewer = declined_tab("clone.pdf")
    other = clone(view)
    V.y_everywhere(other)
    world_activate(view)
    del ASKED[:]
    record = V.declined.Record(other.id(), view.buffer_id(),
                               viewer.claim_gen, "save")
    L.on_close(other)
    other.win.views_.remove(other)
    other.buf.views.remove(other)
    other.valid = False
    V.ask_reload_after_save(record)
    world_settle()
    check("row 337 (D37): the record of a closed view shown in the view "
          "left", refused_asks() == [view.buffer_id()], repr(ASKED))


@row(339)
def _():
    """D39 (V9-3): each PdfPane modal -- the Reload ask, ctrl+s's ask, the
    Copy ask, Discard, the link dialog -- with the setting on: no further
    ask after any; Discard confirmed: no ask at all; Discard cancelled: the
    next refused save of his asks."""
    world_on()
    _p, view, viewer = declined_tab("modals.pdf")
    setting_on(view)
    world_activate(view)
    for label, act in (
            ("ctrl+s's ask", lambda: world_ctrl_s(view)),
            ("ctrl+shift+s's ask", lambda: world_ctrl_s(view, True)),
            ("the Copy ask", lambda: viewer.disk_allows("copy text")),
            ("the link dialog", lambda: V.pdfpane_modal(
                view.buffer_id(), sublime.ok_cancel_dialog,
                "Open this link?", "Open"))):
        del ASKED[:]
        act()
        world_settle()
        check("row 339 (D39): %s -- no ask after it" % label,
              not refused_asks(), repr(ASKED))
    # The SyncTeX error box (loud): the same marker.
    del ASKED[:]
    viewer._sync_told.discard("tool")
    viewer._sync_cannot("tool", "PdfPane: short", "the long text", True)
    world_settle()
    check("row 339 (D39): the SyncTeX error box -- shown, no ask after it",
          any(kind == "error" for kind, _t, _a in ASKED)
          and not refused_asks(), repr(ASKED))
    for confirmed in (True, False):
        del ASKED[:]
        ANSWERS.append(confirmed)
        in_command(P.PdfPaneDropPendingCommand(view).run, None)
        world_settle()
        check("row 339 (D39): Discard %s -- no ask after it" % (
            "confirmed" if confirmed else "cancelled"), not refused_asks(),
            repr(ASKED))
        if confirmed:
            mark(viewer)
        else:
            del ASKED[:]
            world_menu_save(view)
            check("row 339 (D39): after Discard cancelled his save asks",
                  len(refused_asks()) == 1, repr(ASKED))


@row(340)
def _():
    """D40 (V9-4): a plugin reload with a record pending: the new
    generation shows it at its first release."""
    world_on()
    _p, view, viewer = declined_tab("reload.pdf")
    del ASKED[:]
    world_deactivate(WIN.active)        # another program in front
    save_buffer(view.buf, origin=view, quiet=True)
    sublime.drain()
    check("row 340 (D40): pending, mirrored on the view",
          view.settings().get(V.ASK_PENDING) is not None,
          repr(view.settings().get(V.ASK_PENDING)))
    reloaded(340, "vouched", "314")
    world_on()
    wait_for(lambda: V.for_view(view) is not None
             and V.for_view(view).layout is not None)
    world_activate(view)
    world_settle()
    run_for(1500)
    world_settle()
    check("row 340 (D40): the new generation asks it",
          len(refused_asks()) == 1, repr(ASKED))


def world_widget_open(view, command, args, element):
    """An overlay or a panel opened from `view` (RJ16d (1), (5)): the
    command's hook, the view's deactivation inside it, the widget's
    activation, the post hook -- the order the probe logged for
    show_panel find (f2-find-build). The widget, for world_widget_close."""
    widget = FakeWidget(WIN, element)
    L.on_window_command(WIN, command, args)
    world_deactivate(view)
    hook(widget, "on_activated")
    L.on_post_window_command(WIN, command, args)
    return widget


def world_widget_close(view, widget, command):
    """It closes (Escape): the command's hook, the widget's deactivation,
    the view's activation, the post hook."""
    L.on_window_command(WIN, command, {})
    hook(widget, "on_deactivated")
    world_activate(view)
    L.on_post_window_command(WIN, command, {})
    world_settle()


@row(341)
def _():
    """D41, RJ16d (1): the setting on; from the declined tab the command
    palette, Goto Anything, Quick Switch Project and the find panel. Default
    saves the tab at its deactivation (his, quiet: a focus-lost record): no
    ask while the overlay or panel has the focus, one ask once the view is
    active again. Revert: `widget` not holding focus-lost records (the ask
    over the overlay)."""
    for label, command, args, element, closing in (
            ("the command palette", "show_overlay",
             {"overlay": "command_palette"}, "command_palette",
             "hide_overlay"),
            ("Goto Anything", "show_overlay", {"overlay": "goto"},
             "goto_anything", "hide_overlay"),
            ("Quick Switch Project", "show_overlay",
             {"overlay": "prompt_select_workspace"}, "quick_panel",
             "hide_overlay"),
            ("the find panel", "show_panel", {"panel": "find"}, "find",
             "hide_panel")):
        world_on()
        _p, view, viewer = declined_tab("d41.pdf")
        setting_on(view)
        world_activate(view)
        world_settle()
        del ASKED[:]
        widget = world_widget_open(view, command, args, element)
        world_settle()
        check("row 341 (D41): %s open -- no ask over it, the record "
              "pending" % label,
              not refused_asks() and view.buffer_id() in V.ASKS.pending,
              repr((ASKED, V.ASKS.focus, list(V.ASKS.pending))))
        world_widget_close(view, widget, closing)
        check("row 341 (D41): %s closed -- one ask" % label,
              len(refused_asks()) == 1, repr(ASKED))
        world_off()
    # Sublime's own focus-loss save at the palette's opening, no saver: its
    # pre, then the deactivation before its post -- a focus-lost record by
    # the deactivation in its gap (Call 18). Revert: that clause removed.
    world_on(savers=[L])
    _p, view, viewer = declined_tab("d41s.pdf")
    setting_on(view)
    world_activate(view)
    world_settle()
    del ASKED[:]
    widget = FakeWidget(WIN, "command_palette")
    L.on_window_command(WIN, "show_overlay", {"overlay": "command_palette"})
    save_buffer(view.buf, origin=view, quiet=True,
                after_first_pre=lambda: world_deactivate(view))
    hook(widget, "on_activated")
    L.on_post_window_command(WIN, "show_overlay",
                             {"overlay": "command_palette"})
    world_settle()
    check("row 341 (D41): Sublime's own save at the palette -- no ask over "
          "it", not refused_asks(), repr((ASKED, V.ASKS.focus)))
    world_widget_close(view, widget, "hide_overlay")
    check("row 341 (D41): Sublime's own save -- one ask after it",
          len(refused_asks()) == 1, repr(ASKED))
    world_off()


class _LoudSaver(sublime_plugin.EventListener):
    """A focus-lost saver in Packages/User with a plain run_command('save')
    (RJ16d's userloud): Sublime shows U for each of its saves it cannot
    make. It ignores the view's save_on_focus_lost, so our modal's hold
    (Call 21) does not stop it. [model] Its own loop (R32) is cut after
    `cap` saves."""

    def __init__(self, cap=8):
        self.saves, self.cap = 0, cap

    def on_deactivated_async(self, view):
        if view.is_dirty() and view.file_name() and self.saves < self.cap:
            self.saves += 1
            view.run_command("save")


@row(342)
def _():
    """D42, RJ16d (2): a loud User/ saver; File > Save; every ask Cancel:
    one ask, then no ask -- U after a save of it we dropped is ours
    (`u_owed`), so its save at U is ours too; its U boxes counted apart
    (R32: its own loop, cut by the model's cap). Revert: `u_owed` removed
    (the cascade)."""
    loud = _LoudSaver()
    world_on(savers=[DEFAULT_SAVER, L, loud])
    sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
        DEFAULT_SAVER, L, loud]
    _p, view, viewer = declined_tab("d42.pdf")
    setting_on(view)
    world_activate(view)
    world_settle()
    del ASKED[:]
    del BOX_LOG[:]
    # [model] U for his File > Save comes while our ask is up, as RJ16d's
    # userloud logged it (the ask's dialog call at the record's callback,
    # then U's box inside its span): U's deactivation is in our modal.
    ANSWERS.append(lambda: (world_box(view), False)[1])
    save_buffer(view.buf, origin=view, quiet=True)
    world_settle()
    check("row 342 (D42): one ask; the loud saver's U boxes apart",
          len(refused_asks()) == 1,
          repr((refused_asks(), BOX_LOG.count("U"), loud.saves)))
    key(view)
    world_settle()
    check("row 342 (D42): then no ask", len(refused_asks()) == 1,
          repr((len(refused_asks()), BOX_LOG.count("U"))))
    check("row 342 (D42): (info) U boxes, the saver's saves", True,
          repr((BOX_LOG.count("U"), loud.saves)))
    world_off()
    # `u_owed` with no U after it (planted: a loud save Sublime showed no U
    # for): the view's activation clears it, so his next tab switch's save
    # is his and asks. Revert: the activation's clear removed.
    world_on()
    _p, view, viewer = declined_tab("d42b.pdf")
    other = View(Buf("other.txt", "x", scratch=False), WIN)
    setting_on(view)
    world_activate(view)
    world_settle()
    del ASKED[:]
    V.owe_u(view)
    world_activate(view)
    world_tab_switch(view, other)
    world_activate(view)
    world_settle()
    check("row 342 (D42): an activation before any U clears it -- his "
          "switch's save asks", len(refused_asks()) == 1,
          repr((ASKED, dict(V.U_OWED))))


class _CountingDefault(SaveOnFocusLost):
    """Default's saver, its saves counted."""

    def __init__(self):
        self.saves = 0

    def on_deactivated_async(self, view):
        fname = view.file_name()
        if fname and view.is_dirty() \
                and view.settings().get("save_on_focus_lost") is True \
                and os.path.exists(fname):
            self.saves += 1
        SaveOnFocusLost.on_deactivated_async(self, view)


@row(343)
def _():
    """D43, RJ16d (3): the T-child (atomic_save on, the refusal retargets
    the tab), the setting on; File > Save; Cancel: one ask, no Default save
    after it (Call 21: our modal holds save_on_focus_lost false on the views
    it deactivates), and the view's setting back to its own state after the
    drain -- set on the view, or inherited from Preferences. Revert: the
    hold removed (Default's held saves after the ask; on the T-child the
    second opened Sublime's Save As dialog, b-tchild-on)."""
    for how in ("set on the view", "inherited"):
        default = _CountingDefault()
        world_on(savers=[default, L])
        sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
            default, L]
        ATOMIC[0], WINDOWS[0] = True, False
        try:
            _p, view, viewer = declined_tab("d43.pdf")
            if how == "inherited":
                SOFL_PREF[0] = True
                ON.add(view.buf.bid)
            else:
                setting_on(view)
            world_activate(view)
            world_settle()
            del ASKED[:]
            at_ask = []

            def cancel():
                at_ask.append(default.saves)
                # A sync event right after the return, before the async
                # thread answers our box's deactivations: too early to put
                # the setting back.
                sublime.set_timeout(lambda: key(view), 0)
                return False
            ANSWERS.append(cancel)
            world_menu_save(view)
            world_settle()
            asked = len(refused_asks())
            after_ask = default.saves - (at_ask[0] if at_ask else 0)
            key(view)                   # the next sync event
            world_settle()
            own = view.settings()
            back = (own.get("save_on_focus_lost") is True
                    and own.get(V.declined.SOFL_HELD) is None
                    and (("save_on_focus_lost" in own) == (how != "inherited")))
            check("row 343 (D43): %s -- one ask, no Default save after it"
                  % how, asked == 1 and after_ask == 0,
                  repr((asked, after_ask, ASKED)))
            check("row 343 (D43): %s -- the setting back to its own state "
                  "after the drain" % how, back,
                  repr((own.get("save_on_focus_lost"),
                        own.get(V.declined.SOFL_HELD),
                        "save_on_focus_lost" in own, list(V.SOFL_VIEWS))))
        finally:
            ATOMIC[0], WINDOWS[0], SOFL_PREF[0] = False, True, None
            world_off()
    # Sublime's own focus-loss save nested in our Discard dialog (not a
    # Reload ask, so nothing absorbs it): (a) reads the view's own setting,
    # not the hold, so it is ours -- no ask after Discard is cancelled.
    # Revert: (a) reads the held false (his: an ask about it).
    world_on()
    _p, view, viewer = declined_tab("d43a.pdf")
    setting_on(view)
    world_activate(view)
    world_settle()
    del ASKED[:]
    ANSWERS.append(False)               # Discard cancelled: the marks stay
    in_command(P.PdfPaneDropPendingCommand(view).run, None)
    world_settle()
    check("row 343 (D43): Sublime's own save in Discard -- ours, no ask",
          not refused_asks() and any(kind == "ok_cancel" and "Discard" in text
                                     for kind, text, _a in ASKED),
          repr(ASKED))
    world_off()
    # A generation that held it and never put it back (a crash, a reload):
    # plugin_loaded restores from what was kept. Revert: no restore there.
    world_on()
    _p, view, viewer = declined_tab("d43c.pdf")
    own = view.settings()
    own.set("save_on_focus_lost", False)
    own.set(V.declined.SOFL_HELD, ["own", True])
    P.plugin_loaded({})
    check("row 343 (D43): a hold left by the generation before -- back at "
          "plugin_loaded", own.get("save_on_focus_lost") is True
          and own.get(V.declined.SOFL_HELD) is None,
          repr((own.get("save_on_focus_lost"),
                own.get(V.declined.SOFL_HELD))))
    # A held view closed before its restore: put back at on_close (its
    # settings may be a clone's too). Revert: no restore at on_close.
    V.hold_focus_lost(view.buffer_id())
    held = own.get(V.declined.SOFL_HELD)
    hook(view, "on_close")
    check("row 343 (D43): a held view's on_close puts it back",
          held is not None and own.get("save_on_focus_lost") is True
          and own.get(V.declined.SOFL_HELD) is None,
          repr((held, own.get("save_on_focus_lost"))))
    world_off()


@row(344)
def _():
    """D44, RJ16d (5): the find panel up with a query; ctrl+b with a build
    that prints. The build's save (explicit) is refused, and its output
    panel's show_panel deactivates the find widget -- the focus moves
    inside Sublime, not to a box (Call 19). Its ask is shown at its
    callback, with the panel still up, not held until the panel closes.
    [model] U as RJ16d logged it here: a box with no activation after it;
    the order of U and the ask is RJ16d's to show. Revert: `focus` None at
    a deactivation inside show_panel (held until the panel closes)."""
    world_on()
    _p, view, viewer = declined_tab("d44.pdf")
    world_activate(view)
    world_settle()
    finder = world_widget_open(view, "show_panel", {"panel": "find"},
                               "find")
    world_settle()
    del ASKED[:]
    L.on_window_command(WIN, "build", {})
    NO_DRAIN[0] = True
    try:
        save_buffer(view.buf, origin=view, quiet=True)  # its U: below
    finally:
        NO_DRAIN[0] = False
    output = FakeWidget(WIN, "output.exec")
    L.on_window_command(WIN, "show_panel", {"panel": "output.exec"})
    hook(finder, "on_deactivated")
    L.on_post_window_command(WIN, "show_panel", {"panel": "output.exec"})
    L.on_post_window_command(WIN, "build", {})
    world_settle()
    BOX_LOG.append("U")                 # Sublime's U, no activation after
    world_settle()
    check("row 344 (D44): the build's ask with the panel still up, once",
          len(refused_asks()) == 1, repr((ASKED, V.ASKS.focus)))
    world_widget_close(view, finder, "hide_panel")
    check("row 344 (D44): no second ask when the panel closes",
          len(refused_asks()) == 1, repr(ASKED))
    del output





def geometry_reads():
    """BACKEND.geometry, counted: (the count, an undo)."""
    calls = []
    real = BACKEND.geometry

    def counted(*args, **kwargs):
        calls.append(args[0] if args else None)
        return real(*args, **kwargs)
    BACKEND.geometry = counted
    return calls, lambda: BACKEND.__dict__.pop("geometry", None)


@row(311, ORDERS)
def _(route, order):
    """D11 (tF4): a plugin reload during a build that is still writing the
    PDF (a slow figure): the carried build reads nothing before the file is
    complete, then one reload. Revert: the carried claim as a first open."""
    path = copy_of("building.pdf")
    view, viewer = open_tab(path)
    whole = read(path)
    with open(path, "wb") as fh:
        fh.write(whole[:len(whole) // 2])
    calls, undo = geometry_reads()
    try:
        reloaded(311, route, order)
        wait_for(lambda: V.for_view(view) is not None
                 and V.for_view(view).layout is not None, 10)
        new = V.for_view(view)
        check("row 311 (D11): the carried build laid out, nothing read",
              new is not None and new.layout is not None and not calls,
              repr((new, calls)))
        if new is None:
            return
        for _ in range(3):
            tick(new)
        check("row 311 (D11): while the build writes, nothing read, writing",
              not calls and new.disk[0] == "writing",
              repr((calls, new.disk)))
        with open(path, "wb") as fh:
            fh.write(whole)             # the build ends
        later = os.stat(path).st_mtime_ns + 10 ** 9
        os.utime(path, ns=(later, later))
        tick(new)
        wait_for(lambda: new.disk[0] == "claimed"
                 and new.claim == V.file_state(path))
        for _ in range(2):
            tick(new)
        check("row 311 (D11): once complete, one reload, claimed",
              len(calls) == 1 and new.disk[0] == "claimed",
              repr((calls, new.disk)))
    finally:
        undo()


@row(319, ORDERS)
def _(route, order):
    """D19 (A4): a plugin reload of a declined tab: declined stays declined
    -- the line, the setting, nothing read; of a claimed tab whose
    renderer.py changed: the renderer arm reads it once. Revert: the state
    not carried (the clean declined tab reloaded)."""
    world_on()
    # A CLEAN tab declined by reload_on_change off (world_on's), then
    # reload_on_change on before the reload: a state not carried would be
    # read again by the next tick. Clean, so that the tab does not ask first
    # (F1's asks_first: a marked tab declines whatever was carried, and the
    # row would lose its teeth -- the review's R-1).
    path = copy_of("declined.pdf")
    view, viewer = open_tab(path)
    world_activate(view)
    replaced(path)
    tick(viewer)
    claim = viewer.claim
    other_path = copy_of("claimed.pdf")
    other, other_viewer = open_tab(other_path)
    V.RENDERER_STAMP = (1, 1)           # the old generation's renderer.py
    calls, undo = geometry_reads()
    try:
        reloaded(319, route, order)
        world_on()
        V.settings().set("reload_on_change", True)
        wait_for(lambda: all(V.for_view(v) is not None
                             and V.for_view(v).layout is not None
                             for v in (view, other)))
        new, new_other = V.for_view(view), V.for_view(other)
        reloads_ = counting_reloads(new_other)
        for _ in range(3):
            tick(new)
        check("row 319 (D19): declined stays declined: its line, its setting, "
              "its claim, nothing read",
              new.disk[0] == "changed" and new.claim == claim
              and asks_line(view) and view.settings().get(
                  "pdf_pane_disk_changed") is True
              and path not in calls,
              repr((new.disk, calls, asks_line(view))))
        tick(new_other)
        wait_for(lambda: new_other.disk[0] == "claimed"
                 and not new_other._renderer_stale)
        for _ in range(2):
            tick(new_other)
        check("row 319 (D19): the renderer arm reads the claimed tab once",
              reloads_ == ["claimed"] and other_path in calls,
              repr((reloads_, calls)))
    finally:
        undo()



# -- 2b: 'checking the password' while his answer is checked (batch1 2b-1) --

def checking_of(path):
    return "PdfPane: checking the password for %s..." % os.path.basename(path)


def needs_of(path):
    return ("PdfPane: %s needs a password -- PdfPane: Reload asks for it"
            % os.path.basename(path))


def presses(view):
    """Each find press's last line on `view` (a tab or a clone): F3,
    alt+F3, ctrl+f and ctrl+i (pdf_pane_find with the key's from_key), and
    Find All."""
    out = {}
    for name, press in (
            ("F3", lambda: P.PdfPaneFindNextCommand(view).run(
                None, forward=True, from_key=True)),
            ("alt+F3", lambda: P.PdfPaneFindFirstCommand(view).run(None)),
            ("ctrl+f", lambda: P.PdfPaneFindCommand(view).run(
                None, from_key=True)),
            ("ctrl+i", lambda: P.PdfPaneFindCommand(view).run(
                None, from_key=True)),
            ("Find All", lambda: P.PdfPaneFindAllCommand(view).run(None))):
        del STATUS[:]
        press()
        out[name] = STATUS[-1] if STATUS else None
    return out


@row(990)
def _():
    # 2b (batch1 design 'item 2b', 2b-1): his typed password is being
    # checked (the probe held: the check that takes 7-10 s on the rig's
    # 10,368-page AES PDF) -- the tab's own line says so, and every find
    # press in the tab and its clone with it; at the check's every exit
    # _checked ends that line only (compare-and-erase): a Viewer -> erased,
    # none -> "needs a password" again. Reverts in the build report.

    # (a) + (b): the right password.
    reset()
    path, view = locked_front("2b right.pdf")
    other = clone(view)
    with held_probes() as works:
        PANELS.answer(PASSWORD)
        checking = checking_of(path)
        tab_said, clone_said = presses(view), presses(other)
        check("row 990 2b (a) checking: the tab's line, and every press in "
              "the tab and its clone says it",
              err(view) == checking and bool(works)
              and set(tab_said.values()) == {checking}
              and set(clone_said.values()) == {checking},
              repr((err(view), tab_said, clone_said)))
        try:
            for work in list(works):
                work()                  # the verdict, "opens", posted
            BACKEND.gate.clear()        # the load it starts waits here
            sublime.drain()
            loading = V.for_view(view)
            said = presses(view)
            check("row 990 2b (b) it opens: the checking line gone, the "
                  "Viewer's 'loading' only; a press says 'loading'",
                  loading is not None and loading.layout is None
                  and not err(view)
                  and view.get_status("pdfpane") ==
                  "PdfPane: loading 2b right.pdf..."
                  and set(said.values()) ==
                  {"PdfPane: loading 2b right.pdf..."},
                  repr((err(view), view.get_status("pdfpane"), said)))
        finally:
            BACKEND.gate.set()

    # (c) a wrong password: "needs" back, the "Wrong password." prompt.
    reset()
    path, view = locked_front("2b wrong.pdf")
    with held_probes() as works:
        PANELS.answer("not the password")
        was = err(view)
        for work in list(works):
            run_probe(work)
    check("row 990 2b (c) a wrong password: 'needs a password' back, the "
          "Wrong password prompt shown",
          was == checking_of(path) and err(view) == needs_of(path)
          and PANELS.shown[-1:] == ["Wrong password. Password for "
                                    "2b wrong.pdf:"],
          repr((was, err(view), PANELS.shown)))
    PANELS.cancel()

    # (d) the probe raising (F7 -> _let_go): "needs a password" back.
    reset()
    path, view = locked_front("2b raises.pdf")
    real_verdict = P._verdict

    class Planted(BaseException):
        """Past `except Exception`, as F7's; not SystemExit, which is the
        stop's own end and lets go of nothing (exit_probe X9c)."""

    def raising(back, path_, password):
        raise Planted("the probe raises (2b (d))")
    P._verdict = raising
    try:
        with held_probes() as works:
            PANELS.answer(PASSWORD)
            was = err(view)
            with contextlib.redirect_stderr(io.StringIO()):
                for work in list(works):
                    run_probe(work)
    finally:
        P._verdict = real_verdict
    check("row 990 2b (d) the probe raising: 'needs a password' back, "
          "nothing left checking",
          was == checking_of(path) and err(view) == needs_of(path)
          and not P._CHECKING, repr((was, err(view), list(P._CHECKING))))
    PANELS.cancel()

    # (e) a failure of another kind: the verdict "other" -> attach -> the
    # load fails (_kept's "could not open" stands); and the file gone at
    # the verdict (attach's say_missing stands).
    reset()
    path, view = locked_front("2b other.pdf")
    with held_probes() as works:
        PANELS.answer(PASSWORD)
        BACKEND.geometry_fails = True
        with contextlib.redirect_stdout(io.StringIO()):
            for work in list(works):
                run_probe(work)
            wait_for(lambda: V.for_view(view) is None
                     and "could not open" in (err(view) or ""), 20)
            run_for(300)
        BACKEND.geometry_fails = False
    check("row 990 2b (e) a failure of another kind: _kept's 'could not "
          "open' stands",
          err(view) == "PdfPane: could not open 2b other.pdf -- see the "
          "console; PdfPane: Reload tries again", repr(err(view)))
    reset()
    path, view = locked_front("2b gone.pdf")
    with held_probes() as works:
        PANELS.answer(PASSWORD)
        with contextlib.redirect_stdout(io.StringIO()):
            for work in list(works):
                work()                          # the verdict: "opens"
            os.remove(path)                     # gone before its attach
            sublime.drain()
    check("row 990 2b (e) the file gone at the verdict: attach's 'not there "
          "right now' stands",
          err(view) == "PdfPane: 2b gone.pdf is not there right now -- "
          "PdfPane: Reload when it is back", repr(err(view)))

    # (f) L5: the locked kept tab, the prompt cancelled, Reload asks again
    # -- then as (a) and (b).
    reset()
    path, view = locked_front("2b reload.pdf")
    PANELS.cancel()
    ticks()
    asked = len(PANELS.shown)
    P.PdfPaneReloadCommand(view).run(None)
    wait_for(lambda: PANELS.up is not None, 20)
    with held_probes() as works:
        PANELS.answer(PASSWORD)
        was, said = err(view), presses(view)
        try:
            for work in list(works):
                work()
            BACKEND.gate.clear()
            sublime.drain()
            after = err(view), presses(view)
        finally:
            BACKEND.gate.set()
    check("row 990 2b (f) L5, Reload of the locked kept tab: checking, then "
          "'loading' only",
          len(PANELS.shown) == asked + 1 and was == checking_of(path)
          and set(said.values()) == {checking_of(path)}
          and not after[0] and set(after[1].values()) ==
          {"PdfPane: loading 2b reload.pdf..."},
          repr((PANELS.shown[asked:], was, said, after)))

    # (g) the tab closed during the check: nothing raises, nothing written
    # to the dead view.
    reset()
    path, view = locked_front("2b closed.pdf")
    with held_probes() as works:
        PANELS.answer(PASSWORD)
        close(view, "nein")
        dead = not V.live(view)
        before = err(view)
        raised = []
        locked_before = view.id() in V._locked
        try:
            for work in list(works):
                run_probe(work)
        except Exception as e:
            raised.append(e)
    check("row 990 2b (g) the tab closed during the check: nothing raises, "
          "no line written to the dead view",
          dead and not raised and err(view) == before
          and (view.id() in V._locked) == locked_before and not P._CHECKING,
          repr((dead, raised, before, err(view), view.id() in V._locked)))


# The review's rows (changed-on-disk/review.md), adopted: its 901, 902,
# 907 and 910 as 931, 932, 937 and 940 -- the pwfocus rows hold 90x.

def _sha(path):
    import hashlib
    try:
        return hashlib.sha1(read(path)).hexdigest()
    except OSError:
        return None


@row(931)
def _():
    """The review's 901, row 931 here (F4): a Save As (the API's) in the
    declined state, with marks: one ask, Save As's own text, the target not
    created, the PDF unchanged, the marks pending, U once."""
    world_on()
    path, view, viewer = declined_tab("sa.pdf")
    del ASKED[:]
    del BOXES[:]
    sha = _sha(path)
    target = os.path.join(folder(), "copy of sa.pdf")
    save_as(view, target)
    world_settle()
    texts = [t for _k, t, _a in ASKED]
    check("row 931: one ask", len(texts) == 1, repr(texts))
    check("row 931: Save As's text", texts and "the copy was not made"
          in texts[0] and "Then Save As again" in texts[0]
          and "Your unsaved marks stay" in texts[0], repr(texts))
    check("row 931: the target not created, the PDF unchanged, the marks "
          "pending, U once", not os.path.exists(target) and _sha(path) == sha
          and unwritten(view) == 1 and len(BOXES) == 1,
          repr((os.path.exists(target), unwritten(view), BOXES)))


@row(932)
def _():
    """The review's 902, row 932 here (F2): a declined tab with no marks.
    File > Save: master's markless save, no ask, no U (W5). A Save As:
    never U alone -- its refusal asks, its text needing no marks."""
    world_on()
    path, view, viewer = declined_tab("nomarks.pdf", marked=False)
    check("row 932: declined", viewer.disk[0] == "changed", repr(viewer.disk))
    del ASKED[:]
    del BOXES[:]
    world_menu_save(view)
    check("row 932: menu Save, no marks: no ask, no U",
          not ASKED and not BOXES, repr((ASKED, BOXES)))
    world_off()
    world_on()
    path, view, viewer = declined_tab("nomarks2.pdf", marked=False)
    run_for(3000)
    world_settle()
    del ASKED[:]
    del BOXES[:]
    target = os.path.join(folder(), "copy nomarks.pdf")
    save_as(view, target)
    world_settle()
    check("row 932: Save As, no marks: never U alone -- U and its ask",
          len(BOXES) == 1 and len(refused_asks()) == 1
          and not os.path.exists(target), repr((ASKED, BOXES)))


@row(937)
def _():
    """The review's 907, row 937 here (F4): the setting off, his File >
    Save while Discard is up. Discard confirmed: no ask -- no marks left to
    talk about (V9-3); Discard cancelled: one ask after it. Revert: the
    callback's unwritten-marks guard removed (an ask about marks just
    discarded)."""
    for confirmed in (True, False):
        world_on()
        _p, view, viewer = declined_tab("disc%s.pdf" % confirmed)
        world_activate(view)
        del ASKED[:]

        def during(confirmed=confirmed, view=view):
            save_buffer(view.buf, origin=view)
            return confirmed
        ANSWERS.append(during)
        in_command(P.PdfPaneDropPendingCommand(view).run, None)
        world_settle()
        check("row 937: his save during Discard, confirmed=%s: %d ask(s)"
              % (confirmed, 0 if confirmed else 1),
              len(refused_asks()) == (0 if confirmed else 1), repr(ASKED))
        world_off()


@row(940)
def _():
    """F4: a Save As whose PDF another program writes during its copy: the
    check after the copy refuses it -- the target not created, the marks
    pending. Revert: the after-copy check removed (the copy goes over the
    target)."""
    world_on()
    path = copy_of("copied.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    world_activate(view)
    real = V.shutil.copy2

    def copy_then_build(src, dst, *args, **kwargs):
        done = real(src, dst, *args, **kwargs)
        if os.path.abspath(src) == os.path.abspath(path):
            replaced(path)              # a build lands during the copy
        return done
    V.shutil.copy2 = copy_then_build
    target = os.path.join(folder(), "a copy.pdf")
    try:
        save_as(view, target)
    finally:
        V.shutil.copy2 = real
    world_settle()
    check("row 940: refused: the target not created, the marks pending",
          not os.path.exists(target) and unwritten(view) == 1,
          repr((os.path.exists(target), unwritten(view))))


# The review's rows (changed-on-disk/review3.md), adopted: 971 (F2), 972
# (F1), 976 (F5).

def _r3_clear():
    V.SOFL_VIEWS.clear()
    V.SOFL_DEACTIVATIONS.__init__()
    V.U_OWED.clear()


def _r3_state(views):
    """(id, save_on_focus_lost, set on the view, what it keeps held)."""
    out = []
    for v in views:
        s = v.settings()
        out.append((v.id(), s.get("save_on_focus_lost"),
                    "save_on_focus_lost" in s, s.get(V.declined.SOFL_HELD)))
    return out


class _SpySettings:
    """Every set and erase of save_on_focus_lost and our held key."""

    def __init__(self, view):
        self.writes = []
        s = view.settings()
        orig_set, orig_erase = s.set, s.erase
        writes = self.writes

        def set_(k, v, _o=orig_set):
            if k in ("save_on_focus_lost", V.declined.SOFL_HELD):
                writes.append(("set", k, v))
            return _o(k, v)

        def erase_(k, _o=orig_erase):
            if k in ("save_on_focus_lost", V.declined.SOFL_HELD):
                writes.append(("erase", k))
            return _o(k)
        s.set, s.erase = set_, erase_


@row(971)
def _():
    """review3 F2 (the lead's call): a never-changed (claimed) marked tab,
    the setting on (inherited): File > Save and a tab switch hold nothing;
    a modal of ours on it ("Open this link?", Cancel) writes nothing to
    any view's settings, as master. Revert: the hold in every state."""
    _r3_clear()
    SOFL_PREF[0] = True
    default = _CountingDefault()
    world_on(savers=[default, L])
    sublime_plugin.all_callbacks["on_deactivated_async"][:] = [default, L]
    try:
        path = copy_of("r971.pdf")
        view, viewer = open_tab(path)
        ON.add(view.buf.bid)
        other = View(Buf(copy_of("r971.txt", SMALL), "x", scratch=False),
                     WIN)
        world_activate(view)
        world_settle()
        spy = _SpySettings(view)
        mark(viewer)
        world_menu_save(view)
        mark(viewer)
        world_tab_switch(view, other)
        world_activate(view)
        world_settle()
        check("row 971: never-changed tab, Save + tab switch -- nothing "
              "written, nothing held",
              not spy.writes and not V.SOFL_VIEWS and not V.U_OWED
              and viewer.disk[0] == "claimed",
              repr((spy.writes, list(V.SOFL_VIEWS), V.U_OWED, viewer.disk)))
        mark(viewer)
        del ASKED[:]
        ANSWERS.append(False)
        V.pdfpane_modal(view.buffer_id(), sublime.ok_cancel_dialog,
                        "Open this link?", "Open")
        world_settle()
        key(view)
        world_settle()
        check("row 971: a modal on the never-changed tab writes no setting",
              not spy.writes and not V.SOFL_VIEWS
              and _r3_state([view]) == [(view.id(), True, False, None)],
              repr((spy.writes, _r3_state([view]), list(V.SOFL_VIEWS))))
    finally:
        SOFL_PREF[0] = None
        world_off()


@row(972)
def _():
    """review3 F1: a loud saver (ignores the setting) saves at our modal's
    deactivation on a CLAIMED tab -- classed ours, loud, but the save goes
    through, so Sublime shows no U and none is owed. Later the tab is
    marked and declined; his tab switch: one ask (Q11). Revert: u_owed set
    at the pre, refused or not."""
    _r3_clear()
    loud = _LoudSaver()
    world_on(savers=[DEFAULT_SAVER, L, loud])
    sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
        DEFAULT_SAVER, L, loud]
    try:
        path = copy_of("r972.pdf")
        view, viewer = open_tab(path)
        other = View(Buf(copy_of("r972.txt", SMALL), "x", scratch=False),
                     WIN)
        world_activate(view)
        world_settle()
        mark(viewer)
        ANSWERS.append(False)
        in_command(P.PdfPaneDropPendingCommand(view).run, None)
        world_settle()
        stale = dict(V.U_OWED)
        run_for(1500)
        world_settle()
        viewer.add_pending(R.PageAnnotation(
            0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))
        world_settle()
        replaced(path)
        tick(viewer)
        world_settle()
        del ASKED[:]
        del BOX_LOG[:]
        world_tab_switch(view, other)
        world_activate(view)
        world_settle()
        check("row 972: no U owed after a save that went through; declined "
              "later, his tab switch -- one ask",
              not stale and viewer.disk[0] == "changed"
              and len(refused_asks()) == 1,
              repr((stale, viewer.disk[0], refused_asks(), BOX_LOG)))
    finally:
        world_off()


@row(976)
def _():
    """review3 F5: a plugin reload while our box is up (the old
    generation's hold on the view). The new generation's plugin_loaded puts
    nothing back under the old box; after Cancel: one ask, no Default save
    after it, and the view back after the drain. Revert: the load-time
    restore under the old box (Default's held saves after Cancel: 2 asks);
    no answer owed for the old box's deactivation (put back at the sync
    event right after the return, before Default's handler)."""
    _r3_clear()
    default = _CountingDefault()
    world_on(savers=[default, L])
    sublime_plugin.all_callbacks["on_deactivated_async"][:] = [default, L]
    _p, view, viewer = declined_tab("r976.pdf")
    SOFL_PREF[0] = True
    ON.add(view.buf.bid)
    world_activate(view)
    world_settle()
    del ASKED[:]
    during = []

    at_ask = []

    def reload_mid():
        at_ask.append(default.saves)
        reloaded(976, "vouched", "314")
        SAVERS[:] = [default, L]
        sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
            default, L]
        during.append(_r3_state([view]))
        # A sync event right after the old box returns, before the async
        # thread answers its deactivation: too early to put it back.
        sublime.set_timeout(lambda: key(view), 0)
        return False
    ANSWERS.append(reload_mid)
    try:
        world_menu_save(view)
        world_settle()
        saves = default.saves
        world_on(savers=[default, L])
        sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
            default, L]
        ON.add(view.buf.bid)
        world_settle()
        key(view)
        world_settle()
        check("row 976: a reload mid-modal -- still held under the old box",
              during and during[0][0][1] is False,
              repr(during))
        check("row 976: after Cancel -- one ask, no Default save after it",
              len(refused_asks()) == 1 and at_ask
              and default.saves == at_ask[0],
              repr((len(refused_asks()), at_ask, saves, default.saves)))
        check("row 976: the view back after",
              _r3_state([view]) == [(view.id(), True, False, None)],
              repr(_r3_state([view])))
    finally:
        SOFL_PREF[0] = None
        world_off()


# The review's rows (changed-on-disk/review4.md), adopted: its 997 as 981
# (G1), its 990 as 982 (G2); and 983 (E4).

@row(981)
def _():
    """review4 G1 (its 997): a stale `u_owed` (planted on the clone, so no
    activation of the tab clears it) is cleared by a save of the buffer
    that goes through (claimed, marked, File > Save). Revert: no clear at a
    save that goes through."""
    _r3_clear()
    world_on()
    try:
        path = copy_of("r981.pdf")
        view, viewer = open_tab(path)
        twin = clone(view)
        world_activate(view)
        world_settle()
        mark(viewer)
        V.U_OWED[view.buffer_id()] = twin.id()       # planted, stale
        world_menu_save(view)
        run_for(1500)
        world_settle()
        check("row 981: a save that goes through clears a stale u_owed",
              not V.U_OWED and unwritten(view) == 0
              and viewer.disk[0] == "claimed",
              repr((dict(V.U_OWED), unwritten(view), viewer.disk[0])))
    finally:
        world_off()


@row(982)
def _():
    """review4 G2 (its 990): a build's ask with his .tex active, a reload
    under the box, then (the box hidden, R27) he clicks the PDF tab and
    back to the .tex under it; Cancel. The PDF stays held while he leaves
    it under the old box, Default saves nothing of it after, and it comes
    back after. Revert: a restore under an old box's frame."""
    for how in ("own", "inherited"):
        _r3_clear()
        default = _CountingDefault()
        world_on(savers=[default, L])
        sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
            default, L]
        _p, pdf, vp = declined_tab("r982%s.pdf" % how[0])
        tex = text_tab(os.path.join(folder(), "r982%s.tex" % how[0]))
        tex.is_dirty = lambda: False        # only the PDF's saves counted
        if how == "inherited":
            SOFL_PREF[0] = True
            ON.add(pdf.buf.bid)
        else:
            setting_on(pdf)
            tex.settings().set("save_on_focus_lost", True)
        world_activate(tex)
        world_settle()
        del ASKED[:]
        seen, at_ask = [], []

        def under():
            at_ask.append(default.saves)
            reloaded(982, "vouched", "314")
            SAVERS[:] = [default, L]
            sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
                default, L]
            world_deactivate(tex)
            world_activate(pdf)
            seen.append(_r3_state([pdf]))
            world_deactivate(pdf)
            seen.append(_r3_state([pdf]))
            world_activate(tex)
            return False
        ANSWERS.append(under)
        try:
            world_build(WIN, [pdf])
            world_settle()
            world_on(savers=[default, L])
            sublime_plugin.all_callbacks["on_deactivated_async"][:] = [
                default, L]
            if how == "inherited":
                ON.add(pdf.buf.bid)
            world_settle()
            key(tex)
            world_settle()
            check("row 982: %s -- the PDF held while he leaves it under "
                  "the old box; no Default save of it after; back after"
                  % how, seen and seen[-1][0][1] is False and at_ask
                  and default.saves == at_ask[0]
                  and _r3_state([pdf])[0][3] is None
                  and _r3_state([pdf])[0][1] is True,
                  repr((seen, at_ask, default.saves, _r3_state([pdf]))))
        finally:
            SOFL_PREF[0] = None
            world_off()


@row(983)
def _():
    """review4 E4: PdfPane disabled -- no view is left at
    save_on_focus_lost false. (a) Disabled while our box is up: nothing is
    put back under the box, all at its return. (b) Disabled in the drain
    window, a view still held: put back at plugin_unloaded. Then enabled
    again for the rows after. Reverts: no restore at plugin_unloaded; a
    restore under the box."""
    _r3_clear()
    world_on()
    _p, view, viewer = declined_tab("r983.pdf")
    setting_on(view)
    world_activate(view)
    world_settle()
    under = []

    def disable():
        sublime_plugin.unload_plugin(reloads.BOOT)
        under.append(_r3_state([view]))
        return False
    ANSWERS.append(disable)
    try:
        save_buffer(view.buf, origin=view)
        sublime.drain()
        check("row 983: (a) disabled under our box -- still held under it, "
              "back at its return",
              under and under[0][0][1] is False
              and _r3_state([view]) == [(view.id(), True, True, None)],
              repr((under, _r3_state([view]))))
    finally:
        ANSWERS[:] = []
        sublime_plugin.load_plugin(reloads.BOOT)
        sublime.drain()
    world_off()
    world_on()
    _p, view, viewer = declined_tab("r983b.pdf")
    own = view.settings()
    V.hold_focus_lost(view.buffer_id())      # held, its drain not run
    held = own.get(V.declined.SOFL_HELD)
    try:
        sublime_plugin.unload_plugin(reloads.BOOT)
        check("row 983: (b) disabled with a view held -- put back at "
              "plugin_unloaded", held is not None
              and own.get(V.declined.SOFL_HELD) is None
              and own.get("save_on_focus_lost") is None,
              repr((held, own.get("save_on_focus_lost"),
                    own.get(V.declined.SOFL_HELD))))
    finally:
        sublime_plugin.load_plugin(reloads.BOOT)
        sublime.drain()
    world_off()


# --------------------------------------- the write-nothing warning (batch 1)

OVERWRITTEN = "pdf_overwritten"


def bar_plain(name, flushed=0):
    """The plain save's bar line (batch 1 item 1, D-3's table), literal."""
    return ("PdfPane: %s was overwritten with this tab's page text%s -- "
            "probably another plugin's save; this save kept no copy: rebuild "
            "it or restore a backup" % (
                name, " (%d annotation changes lost)" % flushed
                if flushed else ""))


def bar_empty(name):
    return ("PdfPane: %s is now empty -- if no build is writing it, probably "
            "another plugin's save; this save kept no copy: rebuild it or "
            "restore a backup" % name)


def bar_save_as(name, neutral=False):
    return ("PdfPane: %s was overwritten with this tab's page text -- %s; "
            "your annotated copy is kept (see the console)" % (
                name, "by this Save As or another plugin's save" if neutral
                else "probably another plugin's save"))


def later_listener(to, before=None):
    """RIG-1's throwaway listener (find-all/rig/README.txt, 'Batch 1 rig
    questions'): registered after PdfPane's, its on_pre_save points the tab
    back at `to` -- once, for the save it was armed for. `before(view)`
    runs first (a row's own look at the gap)."""
    armed = [True]

    def pre(view):
        if not armed[0]:
            return
        armed[0] = False
        if before is not None:
            before(view)
        if view.file_name() != to:
            view.retarget(to)
    OTHER.plant["on_pre_save"] = pre
    return armed


def overwritten(view):
    return view.get_status(OVERWRITTEN)


def one_page():
    one = os.path.join(ROOT, "one page.pdf")
    if not os.path.exists(one):
        R.subprocess.run(["mutool", "merge", "-o", one, FIXTURE, "1"],
                         capture_output=True)
    return one


def rig1(name="thesis.pdf", marks=1, source=FIXTURE, before=None,
         cloned=True, act=None, opened=None):
    """Row 247 (a)'s plant, RIG-1's measured shape: a tab (70 pages) with
    `marks` marks, a clone of it, the later listener, ctrl+s. Sublime's
    write of the buffer's real text goes where the tab names: the PDF.
    (path, view, viewer, the clone, what the console said)."""
    path = copy_of(name, source)
    view, viewer = open_tab(path)
    if opened is not None:
        opened(view, viewer)
    for _ in range(marks):
        mark(viewer)
    other = None
    if cloned:
        other = clone(view)
        L.on_clone(other)
        L.on_activated(other)
        activate(view)
    later_listener(path, before)
    printed = console(lambda: ((act or ctrl_s)(view), run_for(2500)))
    return path, view, viewer, other, printed


@row(247, [("(a)", "RIG-1's shape"), ("(b)", "no mark"),
           ("(c)", "CRLF, UTF-16"), ("(d)", "already page text"),
           ("(e)", "a second save"), ("(f)", "Hexadecimal 0 B"),
           ("(g)", "0 B in the gap"), ("(h)", "ordinary saves"),
           ("(i)", "1-F Save As"), ("(j)", "an alias Save As"),
           ("(k)", "a normal Save As"), ("(l)", "the remedies"),
           ("(m)", "a reload in flight"), ("(n)", "a fresh load"),
           ("(o)", "a later clone"), ("(p)", "not the document"),
           ("(q)", "a raise in the check"), ("(r)", "2-A"),
           ("(s)", "no state at the pre"), ("(t)", "a refused Save As"),
           ("(u)", "the crossing tick"), ("(v)", "a host line's %%EOF"),
           ("(w)", "the wiring"), ("(x)", "a read-back's bytes")])
def _(arm, label):
    # Batch 1 item 1 (his decision 2026-11-17: warn only): the write-nothing
    # warning. A later listener's on_pre_save points the tab back at the
    # PDF after PdfPane diverted the save (RIG-1, 4/4 on 4215 and 4213), or
    # at the original during a Save As (RIG-4 1-F); Sublime writes the page
    # text over it. PdfPane writes, protects and restores nothing: at the
    # record's last post it says so, on its own key (pdf_overwritten), the
    # bar short, the console full (D-1 to D-3), and the line goes when the
    # file is a complete PDF again (D-4). Each arm's reverts are in
    # design.md section 1's row table (savenet_probe 223 there: that number
    # was taken).
    name = "thesis.pdf"
    tag = "row 247 %s %s" % (arm, label)
    if arm == "(a)":
        path, view, viewer, other, printed = rig1()
        size = len(read(path))
        check("%s: 69 B of '\\n' over the PDF (the plant took), the bar's "
              "line with its bracket, on the tab and its clone" % tag,
              read(path) == b"\n" * 69 and viewer.n_pages() == 70
              and "wrote 1 annotation(s)" in printed
              and overwritten(view) == bar_plain(name, 1)
              and overwritten(other) == bar_plain(name, 1),
              "size=%d bar=%r clone=%r" % (size, overwritten(view),
                                           overwritten(other)))
        full = ("PdfPane: after this save %s (%s) holds 69 bytes of this "
                "tab's page text, not a PDF. A save PdfPane did not direct "
                "wrote them there: probably another plugin's save handler (or "
                "a script) pointed this tab back at %s after PdfPane had sent "
                "the save elsewhere. The 1 annotation change(s) this save had "
                "just written into it are gone with it. This save kept no copy "
                "of it, and undo in the tab cannot bring it back (the tab "
                "holds page text, never the PDF's bytes). If %s is built "
                "(LaTeX), build it again; otherwise restore it from a backup. "
                "Once it is a complete PDF again, the tab follows it as it "
                "follows any change on disk." % (name, path, name, name))
        check("%s: the console's full text, with the path and the size"
              % tag, full in printed, printed[-700:])
    elif arm == "(b)":
        path, view, viewer, other, printed = rig1(marks=0, act=menu_save)
        check("%s: the bar's line without a bracket" % tag,
              read(path) == b"\n" * 69
              and overwritten(view) == bar_plain(name)
              and "annotation change" not in printed,
              "bar=%r" % overwritten(view))
    elif arm == "(c)":
        for shape, size in (("CRLF", 138), ("UTF-16 LE with BOM", 140)):
            reset()
            SHAPE[0] = SHAPES[shape]
            path, view, viewer, other, printed = rig1()
            check("%s: Sublime's write as %s (%d B): the line" % (
                      tag, shape, size),
                  len(read(path)) == size
                  and overwritten(view) == bar_plain(name, 1)
                  and "holds %d bytes" % size in printed,
                  "size=%d bar=%r" % (len(read(path)), overwritten(view)))
    elif arm == "(d)":
        for case in ("69 B of '\\n'", "0 B on a Hexadecimal tab"):
            reset()
            path = copy_of(name)
            view, viewer = open_tab(path)
            hexed = case.startswith("0 B")
            if hexed:
                view.buf.hexadecimal = True
                SHAPE[0] = SHAPES["Hexadecimal (no bytes)"]
            with open(path, "wb") as fh:
                fh.write(b"" if hexed else b"\n" * 69)
            printed = console(lambda: (menu_save(view), run_for(2500)))
            check("%s: the PDF already %s BEFORE the save: no line"
                  % (tag, case), not overwritten(view)
                  and "overwritten" not in printed
                  and "is now empty" not in printed,
                  "bar=%r" % overwritten(view))
    elif arm == "(e)":
        path, view, viewer, other, printed = rig1()
        first = overwritten(view)
        again = console(lambda: (menu_save(view), run_for(2500)))
        check("%s: a second save of the tab keeps the first line, bracket "
              "and all" % tag, first == bar_plain(name, 1)
              and overwritten(view) == first and overwritten(other) == first
              and "overwritten" not in again,
              "first=%r now=%r" % (first, overwritten(view)))
        # A listener armed for every save (review1, class 3): the second
        # save really writes the page text again, and the console says so,
        # but the bar keeps the first line with its lost annotation changes.
        stamp = os.stat(path).st_mtime_ns
        later_listener(path)
        again = console(lambda: (menu_save(view), run_for(2500)))
        check("%s: a listener armed for every save: the second overwrite is on "
              "the console, the bar keeps the first line, bracket and all"
              % tag, os.stat(path).st_mtime_ns != stamp
              and "holds 69 bytes of this tab's page text" in again
              and overwritten(view) == first and overwritten(other) == first,
              "now=%r" % overwritten(view))
    elif arm == "(f)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        view.buf.hexadecimal = True
        SHAPE[0] = SHAPES["Hexadecimal (no bytes)"]
        mark(viewer)
        later_listener(path)
        printed = console(lambda: (ctrl_s(view), run_for(2500)))
        full = ("PdfPane: after this save %s (%s) is empty (0 bytes). If no "
                "build is writing it, a save PdfPane did not direct wrote this "
                "Hexadecimal tab's page text (Sublime writes it as 0 bytes) "
                "over it: probably another plugin's save handler (or a "
                "script) pointed this tab back at %s after PdfPane had sent "
                "the save elsewhere. The 1 annotation change(s) this save had "
                "just written into it are gone with it. This save kept no "
                "copy of it" % (name, path, name))
        check("%s: a Hexadecimal tab, the listener's 0-B write: \"is now "
              "empty\" on the bar and the console" % tag,
              read(path) == b"" and overwritten(view) == bar_empty(name)
              and full in printed,
              "size=%d bar=%r printed=%r" % (len(read(path)),
                                             overwritten(view),
                                             printed[-400:]))
    elif arm == "(g)":
        for case, source in (("one page", one_page()), ("70 pages", FIXTURE)):
            reset()
            path = copy_of(name, source)
            view, viewer = open_tab(path)
            mark(viewer)
            done = []

            def truncate(at, path=path):
                if not done:
                    done.append(at)
                    open(path, "wb").close()
            AFTER_WRITE.append(truncate)
            printed = console(lambda: (ctrl_s(view), run_for(2500)))
            check("%s: a plain tab of %s, the PDF truncated to 0 B in the "
                  "gap (a build's truncate): no line" % (tag, case),
                  done and read(path) == b"" and not overwritten(view)
                  and "is now empty" not in printed,
                  "pages=%d bar=%r" % (viewer.n_pages(), overwritten(view)))
    elif arm == "(h)":
        cases = ("an ordinary save with a mark", "nothing to write",
                 "218 (d)'s newer PDF in the gap", "a half-written %PDF")
        for case in cases:
            reset()
            path = copy_of(name)
            view, viewer = open_tab(path)
            if case != "nothing to write":
                mark(viewer)
            if case.startswith("218"):
                newer = read(path) + b"\n% a newer version\n"
                AFTER_WRITE.append(lambda at, path=path, newer=newer: open(
                    path, "wb").write(newer))
            elif case.startswith("a half"):
                AFTER_WRITE.append(lambda at, path=path: open(
                    path, "wb").write(b"%PDF-1.5\n%"))
            printed = console(lambda: (menu_save(view), run_for(2500)))
            del AFTER_WRITE[:]
            check("%s: %s: no line" % (tag, case),
                  not overwritten(view) and "overwritten" not in printed,
                  "size=%d bar=%r" % (len(read(path)), overwritten(view)))
    elif arm == "(i)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(folder(), "copy.pdf")
        later_listener(path)
        printed = console(lambda: save_as(view, target))
        copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
                  if n.startswith("pdfpane-saveas-")]
        copy = copies[0] if len(copies) == 1 else "?"
        full = ("PdfPane: during the Save As to copy.pdf, %s (%s) was "
                "overwritten with 69 bytes of this tab's page text: probably "
                "another plugin's save handler (or a script) pointed this tab "
                "back at %s. Your annotated PDF is kept in %s. Close this tab "
                "without saving, copy that file over %s, then reopen it."
                % (name, path, name, copy, name))
        c6 = ("PdfPane: the Save As did not create copy.pdf -- nothing was "
              "written there, and your marks are still unsaved; your "
              "annotated PDF is kept in %s" % copy)
        check("%s: RIG-4's shape (copy.pdf never created, the original 69 B):"
              " the Save As bar and console line naming the copy, C-6's line "
              "unchanged" % tag,
              not os.path.exists(target) and read(path) == b"\n" * 69
              and overwritten(view) == bar_save_as(name)
              and full in printed and c6 in printed
              and view.get_status("pdfpane_saveas") == c6,
              "copies=%d bar=%r printed=%r" % (len(copies), overwritten(view),
                                               printed[-600:]))
    elif arm == "(j)":
        for case in ("same", "unknown"):
            reset()
            path = copy_of(name)
            view, viewer = open_tab(path)
            mark(viewer)
            target = os.path.join(folder(), "alias.pdf")
            os.link(path, target)
            if case == "unknown":
                NINEP.update((target, path))
            undo = copy_over_fails("at the open")
            try:
                printed = console(lambda: save_as(view, target))
            finally:
                undo()
                NINEP.clear()
            # Sublime's own "changed on disk" box (row 222 (g)'s route, at
            # af64fd3 too): ours holds the page text under the dirty tab.
            del CHANGED[:]
            check("%s: an alias Save As onto ours (%s), its copy-over "
                  "failing: C-6's line only, no warning" % (tag, case),
                  read(path).startswith(b"\n")
                  and "could not write alias.pdf" in printed
                  and not overwritten(view)
                  and "overwritten" not in printed,
                  "answer=%s bar=%r printed=%r" % (
                      _identity_in_model(target, path), overwritten(view),
                      printed[-300:]))
    elif arm == "(k)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(folder(), "other.pdf")
        with open(target, "wb") as fh:
            fh.write(b"his other file\n")
        printed = console(lambda: save_as(view, target))
        check("%s: a Save As onto a different existing file: no line" % tag,
              "wrote other.pdf" in printed and not overwritten(view)
              and "overwritten" not in printed, "bar=%r" % overwritten(view))
    elif arm == "(l)":
        for case in ("rebuilt, reload_on_change on",
                     "rebuilt, reload_on_change off", "rebuilt, a dirty tab",
                     "restored with its mtime and size (CLAIMED)"):
            reset()
            snap = []

            def keep(view, snap=snap):
                at = view.settings().get("pdf_pane_path")
                snap.append((read(at), os.stat(at).st_mtime_ns))
            path, view, viewer, other, printed = rig1(before=keep)
            said = overwritten(view)
            tick(viewer)
            tick(viewer)
            kept_at_69 = overwritten(view)
            if "off" in case:
                V.settings().set("reload_on_change", False)
            if "dirty" in case:
                # Dirty as Sublime counts it, so its box asks (CHANGED). A
                # mark would not do it here: the put-back's read-back of
                # page text never ends (RS-C4), and K0 waits for it.
                view.set_scratch(False)
                view.buf.modified = True
            dirty = view.is_dirty()
            try:
                if case.startswith("rebuilt"):
                    rewritten(path, read(FIXTURE))
                else:
                    data, stamp = snap[0]
                    with open(path, "wb") as fh:
                        fh.write(data)
                    os.utime(path, ns=(stamp, stamp))
                tick(viewer)
                tick(viewer)
                wait_for(lambda: viewer.disk[0] != "reloading")
                run_for(500)
            finally:
                V.settings().erase("reload_on_change")
            check("%s: %s: the line gone, on the tab and its clone"
                  % (tag, case), said == bar_plain(name, 1)
                  and dirty == ("dirty" in case)
                  and kept_at_69 == said and not overwritten(view)
                  and not overwritten(other),
                  "said=%r at 69 B=%r now=%r state=%r dirty=%s" % (
                      said[:40], kept_at_69[:40], overwritten(view),
                      viewer.disk[0], dirty))
    elif arm == "(m)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        hold = threading.Event()
        real = BACKEND.geometry
        read_at = []

        def geometry(pdf, password=None, **counted):
            boxes = real(pdf, password=password, **counted)    # read now
            read_at.append(len(read(pdf)))
            hold.wait(30)
            return boxes
        BACKEND.geometry = geometry
        try:
            viewer.reload()
            wait_for(lambda: read_at)
            later_listener(path)
            printed = console(lambda: (menu_save(view), run_for(2500)))
            said = overwritten(view)
        finally:
            hold.set()
            del BACKEND.geometry
        wait_for(lambda: viewer.disk[0] != "reloading")
        run_for(500)
        check("%s: a reload in flight across the save, its success after the "
              "post, the file still page text: the line stays" % tag,
              read_at and read_at[0] > 1000 and read(path) == b"\n" * 69
              and said == bar_plain(name) and overwritten(view) == said
              and viewer.disk[0] != "reloading",
              "read=%r said=%r now=%r state=%r" % (
                  read_at, said, overwritten(view), viewer.disk[0]))
    elif arm == "(n)":
        path, view, viewer, other, printed = rig1()
        said = overwritten(view)
        viewer.close()                  # a kept tab: no Viewer
        rewritten(path, read(FIXTURE))
        reloaded = reload_tab(view)
        wait_for(lambda: V.for_view(view) is not None
                 and V.for_view(view).layout is not None)
        run_for(500)
        check("%s: after (a), the file restored, the kept tab's Reload (a "
              "fresh load): the line gone" % tag,
              said == bar_plain(name, 1) and reloaded
              and V.for_view(view) is not viewer and not overwritten(view)
              and not overwritten(other),
              "said=%r now=%r" % (said[:40], overwritten(view)))
    elif arm == "(o)":
        path, view, viewer, other, printed = rig1(cloned=False)
        later = clone(view)
        L.on_clone(later)
        L.on_activated(later)
        sublime.drain()
        placed = viewer.place(later) is not None
        check("%s: a clone opened after the post carries the line" % tag,
              overwritten(view) == bar_plain(name, 1) and placed
              and overwritten(later) == overwritten(view),
              "tab=%r clone=%r" % (overwritten(view)[:40],
                                   overwritten(later)))
    elif arm == "(p)":
        for case, source in (("one page, a 0-B notes.txt", one_page()),
                             ("70 pages, notes.txt written", FIXTURE)):
            reset()
            path = copy_of(name, source)
            view, viewer = open_tab(path)
            notes = os.path.join(os.path.dirname(path), "notes.txt")
            open(notes, "wb").close()
            real_test = L._is_save_as
            L._is_save_as = lambda v, ours: False
            view.retarget(notes)
            if case.startswith("70"):
                later_listener(notes)
            try:
                printed = console(lambda: (menu_save(view), run_for(2500)))
            finally:
                L._is_save_as = real_test
            check("%s: a C-9 record (%s): no line" % (tag, case),
                  "under a name it does not recognise" in printed
                  and (read(notes) == b"\n" * 69 if case.startswith("70")
                       else True)
                  and not overwritten(view)
                  and "overwritten" not in printed,
                  "notes=%d bar=%r" % (len(read(notes)), overwritten(view)))
        reset()
        path = copy_of(name)
        view, viewer = open_tab(path)
        text = text_tab(os.path.join(folder(), "his notes.txt"))
        printed = console(lambda: (menu_save(text), run_for(500)))
        check("%s: another buffer's save: no line" % tag,
              not overwritten(view) and not overwritten(text)
              and "overwritten" not in printed)
    elif arm == "(q)":
        calls, saved = [], {}
        for fn in ("relay_host", "u_owed_at_post", "post_refused"):
            saved[fn] = real = getattr(V, fn)

            def counted(*args, fn=fn, real=real, **kwargs):
                calls.append(fn)
                return real(*args, **kwargs)
            setattr(V, fn, counted)
        real_stat = os.stat
        denied = set()

        def stat(at, *args, **kwargs):
            if at in denied:
                raise PermissionError(13, "Permission denied (the probe)", at)
            return real_stat(at, *args, **kwargs)
        try:
            path = copy_of(name)
            view, viewer = open_tab(path)
            mark(viewer)
            # Another program rewrote the PDF: the flush fails "changed",
            # the save is refused, and its post asks (post_refused).
            replaced(path, FIXTURE)
            AFTER_WRITE.append(lambda at, path=path: denied.add(path))
            os.stat = stat
            try:
                printed = console(lambda: (ctrl_s(view), run_for(500)))
            finally:
                os.stat = real_stat
            run_for(2000)
        finally:
            for fn, real in saved.items():
                setattr(V, fn, real)
        check("%s: the detector's stat raising PermissionError: one console "
              "line, no bar line; relay_host, u_owed_at_post and "
              "post_refused still run" % tag,
              printed.count("PdfPane: could not check %s after the save ("
                            % name) == 1
              and not overwritten(view)
              and {"relay_host", "u_owed_at_post", "post_refused"}
              <= set(calls),
              "calls=%r printed=%r" % (calls, printed[-400:]))
        reset()
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        real_pdf_of = L._pdf_of

        def raising(view):
            raise RuntimeError("planted (the probe): before gap.pdf is set")
        L._pdf_of = raising
        try:
            printed = console(lambda: (menu_save(view), run_for(2500)))
        finally:
            L._pdf_of = real_pdf_of
        check("%s: a raise before gap.pdf is set (fail closed, gap.pdf None):"
              " no check, no line" % tag,
              unwritten(view) == 1 and annots(path) == annots(FIXTURE)
              and not overwritten(view) and "could not check" not in printed,
              "unwritten=%d printed=%r" % (unwritten(view), printed[-300:]))
    elif arm == "(r)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(folder(), "copy.pdf")
        os.link(path, target)
        real = savenet.only_page_lines

        def unreadable(at, *args, **kwargs):
            if at == target:
                raise PermissionError(13, "Permission denied (the probe)", at)
            return real(at, *args, **kwargs)
        savenet.only_page_lines = unreadable
        try:
            printed = console(lambda: save_as(view, target))
        finally:
            savenet.only_page_lines = _only_page_lines
        copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
                  if n.startswith("pdfpane-saveas-")]
        copy = copies[0] if len(copies) == 1 else "?"
        full = ("PdfPane: during the Save As to copy.pdf, %s (%s) was "
                "overwritten with 69 bytes of this tab's page text -- by this "
                "Save As (if copy.pdf is another name for %s: PdfPane could "
                "not read copy.pdf to tell) or by another plugin's save. Your "
                "annotated PDF is kept in %s. Close this tab without saving, "
                "copy that file over %s, then reopen it."
                % (name, path, name, copy, name))
        check("%s: a Save As whose target cannot be read (an alias of ours): "
              "the cause-neutral bar and console line, the copy named" % tag,
              read(path) == b"\n" * 69
              and overwritten(view) == bar_save_as(name, neutral=True)
              and full in printed,
              "bar=%r printed=%r" % (overwritten(view), printed[-500:]))
    elif arm == "(s)":
        for case in ("missing at the pre", "a stat error at the pre"):
            reset()
            path = copy_of(name)
            view, viewer = open_tab(path)
            real_stat = V._stat
            if case.startswith("missing"):
                mark(viewer)
                os.unlink(path)
                later_listener(path)
                act = menu_save
            else:
                # The capture's file_state reads a stat error as None, as
                # it reads a missing file: the error, during PdfPane's pre.
                V._stat = lambda at, real=real_stat, path=path: (
                    None if at == path else real(at))
                later_listener(path, before=lambda v, real=real_stat: (
                    setattr(V, "_stat", real)))
                act = menu_save
            try:
                printed = console(lambda: (act(view), run_for(2500)))
            finally:
                V._stat = real_stat
            check("%s: %s, the listener's page text written there: no line"
                  % (tag, case), read(path) == b"\n" * 69
                  and not overwritten(view) and "overwritten" not in printed,
                  "bar=%r size=%d" % (overwritten(view), len(read(path))))
    elif arm == "(t)":
        WINDOWS[0] = False              # no IX hold: the T-child
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(folder(), "copy.pdf")

        def failing(*args, **kwargs):
            raise RuntimeError("planted (the probe): write_copy")
        viewer.write_copy = failing
        later_listener(path)
        try:
            printed = console(lambda: save_as(view, target))
        finally:
            del viewer.write_copy
            WINDOWS[0] = True
        # Sublime's own "changed on disk" box: the write it was pointed at
        # changed the file under a dirty tab (no guard against Sublime).
        boxed = list(CHANGED)
        del CHANGED[:]
        check("%s: a refused Save As (write_copy failing), the listener's "
              "page text over ours: the plain save's line on ours" % tag,
              "could not write the copy copy.pdf" in printed
              and read(path) == b"\n" * 69
              and overwritten(view) == bar_plain(name),
              "size=%d bar=%r boxes=%r printed=%r" % (
                  len(read(path)), overwritten(view), boxed, printed[-300:]))
    elif arm == "(u)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        tick(viewer)
        stale = viewer.disk
        posted = []

        def crossing():
            # The tick's two reads straddle the flush's _claim: `disk` from
            # before it, `version` after; its stat before Sublime's write.
            real = viewer.disk
            viewer.disk = stale
            try:
                viewer._tick_disk()
            finally:
                viewer.disk = real
            posted.append(viewer.version)
        later_listener(path)
        printed = console(lambda: (menu_save(view, after_first_pre=crossing),
                                   run_for(500)))
        check("%s: a tick crossing the save's claim, its decide(now = claim, "
              "complete = True) after the post: the line stays" % tag,
              posted and stale[1] != viewer.version[1]
              and read(path) == b"\n" * 69
              and overwritten(view) == bar_plain(name, 1),
              "stale=%r claim=%r bar=%r" % (stale, viewer.version,
                                            overwritten(view)))
    elif arm == "(v)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        lay_host(view, viewer, "%%EOF")
        viewer.clear_suffix = lambda *a, **k: None     # it survives the pre
        later_listener(path)
        try:
            printed = console(lambda: (ctrl_s(view), run_for(2500)))
        finally:
            del viewer.clear_suffix
        check("%s: a host line holding %%%%EOF surviving into the listener's "
              "write: the line" % tag,
              b"%%EOF" in read(path) and V.complete_on_disk(path)
              and overwritten(view) == bar_plain(name, 1),
              "size=%d bar=%r" % (len(read(path)), overwritten(view)))
    elif arm == "(x)":
        # Review1 F1 (its arm): a read-back's bytes standing in the buffer --
        # the PDF's own, as Sublime's read left them before write_buffer --
        # and the later listener sends the write onto the PDF, which comes
        # back byte for byte. Not page lines at the pre: no claim
        # (X-API-READBACK), never "overwritten with this tab's page text".
        path = copy_of(name)
        view, viewer = open_tab(path)
        data = read(path)
        V._reading[view.buffer_id()] = V._identity_now(path)
        view.buf.text = data.decode("latin-1")      # latin-1: exact
        later_listener(path)
        try:
            printed = console(lambda: (menu_save(view), run_for(300)))
        finally:
            V._reading.pop(view.buffer_id(), None)
        check("%s: an X-API write of a read-back's bytes (the PDF back byte "
              "for byte): no line" % tag,
              read(path) == data and not overwritten(view)
              and "overwritten" not in printed
              and "page text, not a PDF" not in printed,
              "bar=%r printed=%r" % (overwritten(view), printed[-300:]))
    else:
        long_name = "Dissertation final draft.pdf"
        path = os.path.join("C:\\Users\\Franz\\Documents", long_name)
        widest = 0
        for shape in ("plain", "bracket", "empty", "save as", "neutral"):
            gap = P._Gap()
            gap.flushed = 12 if shape in ("bracket", "empty") else 0
            if shape in ("save as", "neutral"):
                gap.save_as = (os.path.join(ROOT, "copy.pdf"), path,
                               (os.path.join(TEMP, "pdfpane-saveas-x.pdf"),
                                None), False, None)
                gap.landed = None if shape == "neutral" else False
            for leaf in (name, long_name):
                at = os.path.join(os.path.dirname(path), leaf)
                bar, full = L._overwritten_lines(
                    gap, at, 0 if shape == "empty" else 69)
                widest = max(widest, len(bar)) if leaf == name else widest
                check("%s: %s, %s: the bar's line %d characters (<= 180 for "
                      "thesis.pdf), its console twin names the path" % (
                          tag, shape, leaf, len(bar)),
                      bar.startswith("PdfPane: %s " % leaf)
                      and (len(bar) <= 180 or leaf != name)
                      and full.startswith("PdfPane: ") and at in full
                      and len(full) > len(bar), bar)
        print("INFO row 247 (w): the widest bar for thesis.pdf: %d" % widest)


# ------------------------------- a mark after the overwrite (batch 1, item 1)

def mark_line(name="thesis.pdf"):
    return ("PdfPane: %s was overwritten -- a mark needs the PDF back "
            "(rebuild it or restore a backup)" % name)


@row(249, [("(a)", "the read-back's hold"), ("(b)", "the disk check"),
           ("(c)", "the line cleared"), ("(d)", "rebuilt before the poll"),
           ("(e)", "the hold ended first"), ("(f)", "after a Save As")])
def _(arm, label):
    # Batch 1 item 1 (his decision 2026-11-18, after the rig's 'F2 box'
    # run, which refuted F2's premise and dropped R-F2/R-F3): while the tab
    # carries pdf_overwritten, a refused mark says the file was overwritten
    # and a mark needs the PDF back -- in place of the read-back's "mark
    # again in a moment" and the disk check's "a build may still be writing
    # it"; once the line clears, the usual refusals return. Every route a
    # mark is refused on: the hold's (Highlight, Undo and Redo mark, Drop
    # pending, Add a note, its commit, Remove, the highlight's late answer;
    # from a clone too) and the disk check's (Highlight's disk_allows,
    # highlight_at's read_refused, a one-shot's kept_read). Reverts: the
    # hold's line kept; each disk check's line kept; the key ignored.
    name = "thesis.pdf"
    tag = "row 249 %s %s" % (arm, label)
    if arm == "(f)":
        # Review1 R2-2: after RIG-4's Save As shape the mark's line points
        # at the kept copy, as the bar's does. F1's real path, WITHOUT the
        # belt (the review's R-2): no read-back holds the tab, so the refusal
        # is the disk check's, once the poll has seen the page text written
        # over the PDF -- one tick before the press makes that order fixed.
        # A press BEFORE that tick can wait on "looking for the word..."
        # while the tab is WRITING (X-F1-1F-PRESS, class 3, predates F1).
        BELT[0] = False
        path = copy_of(name)
        view, viewer = open_tab(path)
        x, y = word_point(viewer, 1)
        mark(viewer)
        later_listener(path)
        console(lambda: save_as(view, os.path.join(folder(), "copy.pdf")))
        tick(viewer)
        del STATUS[:]
        held = len(viewer.pending)
        P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        run_for(200)
        want = ("PdfPane: %s was overwritten -- a mark needs the PDF back; "
                "your annotated copy is kept (see the console)" % name)
        said = view.get_status("pdfpane_sync")
        check("%s: a mark refused after the 1-F Save As points at the kept "
              "copy -- the disk check's line on the tab (F1, no belt), the "
              "tab WRITING, no mark made or lost" % tag,
              overwritten(view).endswith(
                  "your annotated copy is kept (see the console)")
              and said == want and viewer.disk[0] == "writing"
              and len(viewer.pending) == held,
              "bar=%r said=%r disk=%r pending=%d/%d" % (
                  overwritten(view)[-60:], said, viewer.disk,
                  len(viewer.pending), held))
        return
    point = []
    path, view, viewer, other, printed = rig1(
        opened=lambda view, viewer: point.extend(word_point(viewer, 1)))
    x, y = point
    if arm == "(a)":
        held = V.reading_back(view)

        def note_commit():
            # its panel was opened before the hold began: Enter in it now
            PANELS.answer("a note typed in the gap")
        routes = [
            ("Highlight this word", lambda: P.PdfPaneHighlightHereCommand(
                view).run(None, {"x": x, "y": y})),
            ("Highlight from the clone", lambda: P.PdfPaneHighlightHereCommand(
                other).run(None, {"x": x, "y": y - other.y})),
            ("Undo mark", lambda: P.PdfPaneUndoMarkCommand(view).run(None)),
            ("Redo mark", lambda: P.PdfPaneRedoMarkCommand(view).run(None)),
            ("Drop pending", lambda: P.PdfPaneDropPendingCommand(view).run(
                None)),
            ("Add a note", lambda: P.PdfPaneNoteHereCommand(view).run(
                None, {"x": x, "y": y})),
            ("Remove", lambda: P.PdfPaneRemoveHereCommand(view).run(
                None, {"x": x, "y": y})),
            ("the highlight's late answer", lambda: viewer._highlight_done(
                0, ("word", ELSEWHERE), None)),
        ]
        for route, act in routes:
            del STATUS[:]
            before = list(viewer.pending)
            act()
            run_for(200)
            check("%s: %s: %r" % (tag, route, mark_line()[9:40]),
                  held and STATUS and STATUS[-1] == mark_line()
                  and not any("read back" in m for m in STATUS)
                  and viewer.pending == before,
                  "held=%s said=%r" % (held, STATUS[-2:]))
        # The note's commit: a panel opened before the save, Enter after.
        reset()
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        open_note(view, viewer)
        later_listener(path)
        console(lambda: (ctrl_s(view), run_for(2500)))
        del STATUS[:]
        note_commit()
        run_for(200)
        check("%s: a note's commit (Enter in its panel after the overwrite)"
              % tag, V.reading_back(view) and STATUS
              and STATUS[0] == mark_line()
              and not any("read back" in m for m in STATUS),
              "said=%r" % STATUS[-2:])
        PANELS.cancel()
    elif arm == "(b)":
        # No hold (it can end while the file is still page text: its last
        # view closed, a race), the disk check's WRITING.
        V._reading.pop(view.buffer_id(), None)
        tick(viewer)
        tick(viewer)
        state = viewer.disk[0]

        def sync():
            return view.get_status("pdfpane_sync")
        P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        by_command = sync()
        viewer.clear_sync_status()
        viewer.highlight_at(x, y)
        by_highlight_at = sync()
        viewer.clear_sync_status()
        version = viewer.version
        viewer.kept_read(version, (0, 0), "highlighted", lambda: None,
                         lambda: None)
        by_kept_read = sync()
        viewer.paused = False
        viewer.clear_sync_status()
        check("%s: in %r, no hold: Highlight's disk check, highlight_at's and "
              "a one-shot's kept_read each say the overwritten line"
              % (tag, state), state == "writing" and not viewer.pending
              and by_command == by_highlight_at == by_kept_read == mark_line(),
              "command=%r highlight_at=%r kept_read=%r" % (
                  by_command, by_highlight_at, by_kept_read))
        # A failed Reload of the page text: CHANGED, whose dialog offers a
        # Reload that cannot help -- the line instead, no dialog.
        reload_tab(view)
        wait_for(lambda: viewer.disk[0] != "reloading")
        run_for(200)
        viewer.clear_sync_status()
        dialogs = []
        real = sublime.ok_cancel_dialog
        sublime.ok_cancel_dialog = lambda *a, **k: dialogs.append(a) or False
        try:
            P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        finally:
            sublime.ok_cancel_dialog = real
        check("%s: after a failed Reload (%r): the line, no dialog" % (
                  tag, viewer.disk[0]),
              viewer.disk[0] == "changed" and not dialogs
              and sync() == mark_line(),
              "dialogs=%d sync=%r" % (len(dialogs), sync()))
    elif arm == "(d)":
        # Review1 R2-1, its (r1): a failed Reload (CHANGED), then the PDF
        # rebuilt and NO tick yet: the mark's line would be false, and it
        # would hide the CHANGED dialog whose Reload now helps. The refused
        # mark reads the file first: the warning goes, the dialog asks.
        V._reading.pop(view.buffer_id(), None)
        tick(viewer)
        tick(viewer)
        reload_tab(view)
        wait_for(lambda: viewer.disk[0] != "reloading")
        run_for(200)
        state = viewer.disk[0]
        rewritten(path, read(FIXTURE))
        viewer.clear_sync_status()
        dialogs = []
        real = sublime.ok_cancel_dialog
        sublime.ok_cancel_dialog = lambda *a, **k: dialogs.append(a) or False
        try:
            P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        finally:
            sublime.ok_cancel_dialog = real
        check("%s: rebuilt before the poll's decide (%r): the warning gone "
              "from the tab and its clone, the CHANGED dialog asks, no mark "
              "line" % (tag, state), state == "changed"
              and not overwritten(view) and not overwritten(other)
              and len(dialogs) == 1 and "changed on disk" in dialogs[0][0]
              and view.get_status("pdfpane_sync") != mark_line(),
              "bar=%r dialogs=%r sync=%r" % (overwritten(view)[:30],
                                             dialogs, view.get_status(
                                                 "pdfpane_sync")))
    elif arm == "(e)":
        # Its (r4), the rig's order: the rebuild, then Sublime's reload of
        # the clean buffer reaches read_back_done before any poll; the file
        # moved, so the read is issued again and the hold stays a moment.
        # The refused mark reads the file first: the warning goes, and the
        # hold's own (true) line speaks; once that read is taken out and the
        # poll has claimed the rebuilt PDF, the highlight is made.
        rewritten(path, read(FIXTURE))
        V.read_back_done(view)
        del STATUS[:]
        P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        refused = list(STATUS)
        gone = not overwritten(view) and not overwritten(other)
        run_for(100)                    # the read lands: the PDF's bytes
        viewer.last_stat = time.time()  # the poll's repair, not its tick
        viewer.poll()
        sublime.drain()
        ended = not V.reading_back(view)
        tick(viewer)                    # the poll claims the rebuilt PDF
        tick(viewer)
        wait_for(lambda: viewer.disk[0] != "reloading")
        run_for(500)
        P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        wait_for(lambda: viewer.pending, 30)
        run_for(200)
        check("%s: the PDF back and the hold re-issued before the poll: the "
              "warning gone, the hold's own line, then the highlight made"
              % tag, gone and refused and "is being read back -- mark again "
              "in a moment" in refused[-1] and ended
              and len(viewer.pending) == 1,
              "gone=%s refused=%r ended=%s pending=%d" % (
                  gone, refused[-1:], ended, len(viewer.pending)))
    else:
        said = overwritten(view)
        rewritten(path, read(FIXTURE))
        tick(viewer)
        tick(viewer)
        wait_for(lambda: viewer.disk[0] != "reloading")
        run_for(500)
        cleared = not overwritten(view)
        del STATUS[:]
        P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        check("%s: the PDF rebuilt, the line cleared: the usual refusal again "
              "(the model's hold has no watcher to end it)" % tag,
              said and cleared and V.reading_back(view)
              and STATUS and "is being read back -- mark again in a moment"
              in STATUS[-1],
              "cleared=%s said=%r" % (cleared, STATUS[-2:]))
        V._reading.pop(view.buffer_id(), None)
        data = read(path)
        with open(path, "wb") as fh:
            fh.write(data[:len(data) // 2])
        later = os.stat(path).st_mtime_ns + 3 * 10 ** 9
        os.utime(path, ns=(later, later))
        tick(viewer)
        tick(viewer)
        P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
        check("%s: ... and the disk check's own line in WRITING" % tag,
              viewer.disk[0] == "writing" and view.get_status(
                  "pdfpane_sync") == V.declined.writing_line(path),
              "state=%r sync=%r" % (viewer.disk[0],
                                    view.get_status("pdfpane_sync")))
        rewritten(path, data)
        tick(viewer)
        tick(viewer)
        wait_for(lambda: viewer.disk[0] != "reloading")
        run_for(500)


# ------------------------------- batch 2: a Save As's failure line, the hex tab

def save_line(view):
    return view.get_status("pdfpane_save")


def not_left(name="copy.pdf", n=1, tail="Save As again"):
    return ("PdfPane: your %d mark%s not in %s yet -- the Save As left no file "
            "there; %s" % (n, " is" if n == 1 else "s are", name, tail))


@row(250, [("(a)", "the X-API Save As"), ("(b)", "the copy-over fails"),
           ("(c)", "an existing target deleted"), ("(d)", "ours missing"),
           ("(e)", "ours loading"), ("(f)", "a mark after (a)"),
           ("(g)", "a kept tab's clone"), ("(h)", "the copy fails")])
def _(arm, label):
    # Batch 2 item 1 (design.md section 1): the save line after a failed
    # Save As tells the truth about the file it names. 1-a: a target that
    # did not exist when the save began and is not there now was not
    # "deleted or moved" -- "the Save As left no file there" (_target_cause,
    # "not left"); 1-b: a refusal whose cause is our PDF's ("changed",
    # "missing", "not open", "loading") names our PDF, not the target; and
    # (h), the coordinator's call: PdfPane's own TEMP copy failing is "copy
    # failed", never "found copy.pdf unwritable". Each arm's revert is the
    # design's.
    name = "thesis.pdf"
    tag = "row 250 %s %s" % (arm, label)
    path = copy_of(name)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "copy.pdf")
    if arm in ("(a)", "(f)", "(g)"):
        # Row 247 (i)'s plant: RIG-4 1-F, copy.pdf never created.
        later_listener(path)
        said = save_as(view, target)
        first = save_line(view)
        if arm == "(a)":
            check("%s: copy.pdf never created: \"the Save As left no file "
                  "there\", not \"deleted or moved\"" % tag,
                  not os.path.exists(target) and first == not_left(),
                  "line=%r" % first)
        elif arm == "(f)":
            mark(viewer)                # refresh_save_status
            run_for(200)
            check("%s: after another mark the words stay, the count follows"
                  % tag, first == not_left()
                  and save_line(view) == not_left(n=2),
                  "first=%r now=%r" % (first, save_line(view)))
        else:
            other = clone(view)
            L.on_clone(other)
            viewer.close()              # a kept tab: no loaded Viewer
            V.refresh_save_status(view)
            check("%s: no loaded Viewer: the tab's line and its clone's go "
                  "through PdfPane: Reload" % tag,
                  first == not_left()
                  and save_line(view) == not_left(
                      tail="PdfPane: Reload, then Save As again")
                  and save_line(other) == not_left(
                      tail="PdfPane: Reload in its other tab, then Save As "
                      "again"),
                  "tab=%r clone=%r" % (save_line(view), save_line(other)))
    elif arm == "(b)":
        undo = copy_over_fails("at the open")
        try:
            said = save_as(view, target)
        finally:
            undo()
        check("%s: the copy-over failing over a target Sublime made, PdfPane "
              "removing it: \"left no file there\"" % tag,
              not os.path.exists(target) and save_line(view) == not_left(),
              "line=%r" % save_line(view))
    elif arm == "(c)":
        with open(target, "wb") as fh:
            fh.write(b"his old copy\n")
        gone = []
        AFTER_WRITE.append(lambda at: at == target and not gone
                           and (gone.append(at), os.unlink(target)))
        said = save_as(view, target)
        check("%s: his existing copy.pdf deleted by a writer in the gap: "
              "\"found it deleted or moved\" (true; since 1c-2 its remedy "
              "is a Save As)" % tag,
              gone and not os.path.exists(target) and save_line(view) == (
                  "PdfPane: your 1 mark is not in copy.pdf yet -- the last "
                  "save attempt found it deleted or moved; Save As again"),
              "line=%r" % save_line(view))
    elif arm == "(d)":
        os.unlink(path)
        said = save_as(view, target)
        check("%s: our PDF deleted before the Save As: the line names "
              "thesis.pdf, not copy.pdf" % tag, save_line(view) == (
                  "PdfPane: your 1 mark is not in thesis.pdf yet -- the last "
                  "save attempt found it deleted or moved; save again when it "
                  "is back"),
              "line=%r" % save_line(view))
    elif arm == "(e)":
        V._reading[view.buffer_id()] = V._identity_now(path)
        try:
            said = save_as(view, target)
        finally:
            V._reading.pop(view.buffer_id(), None)
        check("%s: a Save As during a read-back: \"thesis.pdf has not "
              "finished loading\"" % tag, save_line(view) == (
                  "PdfPane: thesis.pdf has not finished loading -- your 1 mark "
                  "is kept; save again in a moment"),
              "line=%r" % save_line(view))
    else:
        def failing(*args, **kwargs):
            raise RuntimeError("planted (the probe): write_copy")
        viewer.write_copy = failing
        try:
            printed = console(lambda: save_as(view, target))
        finally:
            del viewer.write_copy
        check("%s: PdfPane's TEMP copy failing: \"could not make its copy\", "
              "not \"found copy.pdf unwritable\"" % tag,
              not os.path.exists(target)
              and "could not write the copy copy.pdf" in printed
              and save_line(view) == (
                  "PdfPane: your 1 mark is not in copy.pdf yet -- PdfPane "
                  "could not make its copy for the Save As (see the "
                  "console); Save As again"),
              "line=%r" % save_line(view))


@row(251, [("(a)", "Hexadecimal, then Western"),
           ("(b)", "Western, then Hexadecimal")])
def _(arm, label):
    # Batch 2 item 3 (design.md section 3; no product change): Sublime
    # re-detects a Hexadecimal-loaded tab as Western after a save's
    # put-back (its re-read; no guard against it). What makes it harmless,
    # pinned: every save reads the encoding at ITS pre (gap.hexed), and the
    # buffer is page lines, so (a) a hex tab saved, then re-detected as
    # Western and saved again, writes both marks into an intact PDF, and the
    # overwrite after it says the page-text words; (b) the reverse, a
    # Western tab turned Hexadecimal, whose overwrite writes 0 B: "is now
    # empty". The model plants the change. Revert ((b)): gap.hexed cached
    # from the open (False), the 0 B unseen.
    name = "thesis.pdf"
    tag = "row 251 %s %s" % (arm, label)
    path = copy_of(name)
    view, viewer = open_tab(path)
    marks = annots(path)
    if arm == "(a)":
        view.buf.hexadecimal = True
        SHAPE[0] = SHAPES["Hexadecimal (no bytes)"]
        mark(viewer)
        console(lambda: (ctrl_s(view), run_for(2500)))
        first = (read(path)[:5] == b"%PDF-" and V.complete_on_disk(path)
                 and annots(path) == marks + 1 and unwritten(view) == 0)
        view.buf.hexadecimal = False    # Sublime's re-detect: Western
        SHAPE[0] = None
        mark(viewer)
        console(lambda: (ctrl_s(view), run_for(2500)))
        second = (read(path)[:5] == b"%PDF-" and V.complete_on_disk(path)
                  and annots(path) == marks + 2 and unwritten(view) == 0)
        later_listener(path)
        mark(viewer)
        console(lambda: (ctrl_s(view), run_for(2500)))
        check("%s: both saves intact with their marks; the overwrite after "
              "the re-detect says the page-text words" % tag,
              first and second and read(path) == b"\n" * 69
              and overwritten(view) == bar_plain(name, 1),
              "first=%s second=%s size=%d bar=%r" % (
                  first, second, len(read(path)), overwritten(view)[:60]))
    else:
        mark(viewer)
        console(lambda: (ctrl_s(view), run_for(2500)))
        first = annots(path) == marks + 1 and V.complete_on_disk(path)
        view.buf.hexadecimal = True     # now Hexadecimal
        SHAPE[0] = SHAPES["Hexadecimal (no bytes)"]
        later_listener(path)
        mark(viewer)
        console(lambda: (ctrl_s(view), run_for(2500)))
        check("%s: the overwrite writes 0 B: \"is now empty\"" % tag,
              first and read(path) == b"" and overwritten(view)
              == bar_empty(name),
              "first=%s size=%d bar=%r" % (first, len(read(path)),
                                           overwritten(view)[:60]))


# ----------------------- batch 2 item 2: a load start ends the no-document line

def loading_line(name):
    return "PdfPane: loading %s..." % name


def find_press_line(view):
    """What a find key says on a tab with no laid-out document (L-1's
    say_not_ready, through PdfPaneBase.loaded)."""
    del STATUS[:]
    P.PdfPaneBase(view).loaded()
    return STATUS[-1] if STATUS else None


def held_load(view, act, meanwhile=None):
    """`act` starts a load whose geometry waits at the gate; the bar reads
    meanwhile (and `meanwhile()` runs); then the gate opens and the load
    ends."""
    BACKEND.gate.clear()
    try:
        act()
        sublime.drain()
        viewer = V.for_view(view)
        seen = (view.get_status("pdfpane"), err(view),
                viewer is not None and viewer.layout is None)
        if meanwhile is not None:
            meanwhile()
        return viewer, seen
    finally:
        BACKEND.gate.set()


def reopen_as_list(view, path):
    """matches.List._reopen's reader (matches.py, R6/C102) for a tab with
    no laid-out Viewer, on a stand-in list: "kept" when it reads the tab's
    pdfpane_err (focused, its own line), else its not-ready line."""
    import PdfPane.core.matches as M
    said = []
    stand_in = types.SimpleNamespace(
        caret_view_id=None, rows=[types.SimpleNamespace(page=0)],
        row_at_caret=lambda: 0, panel=None, pressed_from=None, pending=None,
        window=WIN, token=1, identity=types.SimpleNamespace(path=path),
        _refuse=lambda window, text: said.append(text),
        _open=lambda *a: said.append("opened"),
        _opening=lambda *a: said.append("opening"))
    real = P.open_at
    P.open_at = lambda *a, **k: said.append("kept: focused")
    try:
        M.TabList._reopen(stand_in, None)
    finally:
        P.open_at = real
    return said


def kept_tab(path):
    """A restored tab with a mark whose load fails ("could not open", a
    broken file): kept, no Viewer (row 236's route)."""
    view = restored(path, 1)
    BACKEND.geometry_fails = True
    try:
        rebuilt()
        wait_for(lambda: "could not open" in err(view), 20)
    finally:
        BACKEND.geometry_fails = False
    return view


@row(252, [("(a)", "a kept tab's Reload"), ("(b)", "a missing file back"),
           ("(c)", "no renderer, then one"), ("(d)", "the load fails again"),
           ("(e1)", "a stuck tab, real"), ("(e2)", "a stuck tab, planted"),
           ("(f)", "a link line, then a reload"),
           ("(g)", "a carried start"), ("(h)", "Find All's reopen")])
def _(arm, label):
    # Batch 2 item 2 (design.md section 2 with the attack's settlements):
    # rule 2-a, a load start (Viewer.start's "loading x.pdf...") erases
    # pdfpane_err over every view of the buffer -- the lines about why there
    # was no document (D1-D5) and an earlier Viewer's pages or presses
    # (R1-R3, P1-P3) -- unless the buffer is stuck (S-6, the save state; a
    # belt: a stuck tab gets no Viewer). Reverts: no erase in start() ((a)
    # (b) (c) (h)); the erase after _kept's fresh line ((d)); the stuck
    # exception removed ((e2)); the erase before _start_carried ((g)). (f)
    # pins that a reload (no start) keeps master's eraser. A slow geometry
    # (the gate) holds the load.
    name = "thesis.pdf"
    tag = "row 252 %s %s" % (arm, label)
    path = copy_of(name)
    if arm in ("(a)", "(d)", "(h)"):
        view = kept_tab(path)
        BACKEND.geometry_fails = arm == "(d)"
        kept_line = err(view)
        other = clone(view)
        L.on_clone(other)
        # An earlier Viewer's R2 line on the clone (attack 3-a): a page
        # that could not be drawn, said on its place.
        other.set_status("pdfpane_err", "PdfPane: page 3 could not be drawn "
                         "-- see the console")
        if arm == "(d)":
            starts = len(STARTS)
            try:
                reload_tab(view)
                # The Reload's own load has run and failed (its Viewer gone),
                # never the old line read as the new.
                wait_for(lambda: len(STARTS) > starts
                         and V.for_view(view) is None, 20)
                run_for(200)
            finally:
                BACKEND.geometry_fails = False
            check("%s: still broken, the Reload's load fails again: _kept's "
                  "fresh \"could not open\" stands" % tag,
                  kept_line and err(view).startswith(
                      "PdfPane: could not open %s" % name)
                  and V.for_view(view) is None, "err=%r" % err(view))
            return
        during = []
        viewer, seen = held_load(
            view, lambda: reload_tab(view),
            lambda: during.extend([err(other), find_press_line(view),
                                   reopen_as_list(view, path)]))
        clone_err, press, said = during
        if arm == "(h)":
            wait_for(lambda: loaded(view), 20)
            check("%s: a row followed while the Reload's load runs: read as "
                  "loading (\"not ready yet\"), not as a kept tab" % tag,
                  seen[2] and said == ["PdfPane: %s is not ready yet" % name],
                  "said=%r seen=%r" % (said, seen))
            return
        wait_for(lambda: loaded(view), 20)
        check("%s: \"could not open\", fixed on disk, PdfPane: Reload, the "
              "load held: only \"loading %s...\", no pdfpane_err on the tab "
              "or its clone (an earlier Viewer's line), a find key says "
              "loading; then the page line" % (tag, name),
              kept_line and seen == (loading_line(name), "", True)
              and clone_err == "" and press == loading_line(name)
              and loaded(view) and not err(view),
              "seen=%r clone=%r press=%r" % (seen, clone_err, press))
    elif arm == "(b)":
        for route in ("Q-ACT's activation retry", "PdfPane: Reload"):
            reset()
            path = copy_of(name)
            view = kept_tab(path)
            data = read(path)
            os.unlink(path)
            reload_tab(view)                # attach: say_missing
            sublime.drain()
            missing = err(view)
            with open(path, "wb") as fh:
                fh.write(data)
            viewer, seen = held_load(view, (lambda: activate(view))
                                     if route.startswith("Q-ACT")
                                     else (lambda: reload_tab(view)))
            wait_for(lambda: loaded(view), 20)
            check("%s: \"not there right now\", the file back, %s, the load "
                  "held: only \"loading %s...\"" % (tag, route, name),
                  "not there" in missing and seen == (loading_line(name), "",
                                                      True),
                  "missing=%r seen=%r" % (missing, seen))
    elif arm == "(c)":
        saved = V._backend, V._backend_error, V._discovery_started
        V._backend, V._backend_error, V._discovery_started = None, None, True
        try:
            view = restored(path, 1)
            rebuilt()                       # attach: no renderer yet
            sublime.drain()
            no_renderer = err(view)
            # Discovery answers; rebuild_views (plugin_loaded's, after
            # discovery) attaches the tab.
            viewer, seen = held_load(view, lambda: (
                V._discovered(BACKEND, None), rebuilt()))
        finally:
            V._backend, V._backend_error = BACKEND, None
            V._discovery_started = saved[2]
        wait_for(lambda: loaded(view), 20)
        check("%s: \"no renderer yet\", discovery answers, rebuild_views "
              "attaches, the load held: only \"loading %s...\"" % (tag, name),
              "no renderer yet" in no_renderer
              and seen == (loading_line(name), "", True),
              "before=%r seen=%r" % (no_renderer, seen))
    elif arm == "(e1)":
        # Row 224 (a)'s route: a plugin reload inside a Save As's gap (the
        # post withheld past it).
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(folder(), "target.pdf")
        save_as(view, target, act=lambda v: menu_save(v, withhold_post=True))
        reloaded(252, "vouched", "314")
        line = err(view)
        stuck = V.stuck(view)
        reload_tab(view)
        sublime.drain()
        run_for(500)
        after = err(view)
        no_viewer = V.for_view(view) is None
        hook(view, "on_post_save")          # the late post, a stuck one's
        run_for(500)
        close(view, answer="nein")          # as row 224 (a) leaves it
        run_for(500)
        check("%s: a stuck tab (a plugin reload in its save's gap), PdfPane: "
              "Reload: no Viewer starts, the S-6 line stays" % tag,
              stuck and line and no_viewer and after == line,
              "line=%r after=%r viewer=%s" % (
                  line, after, not no_viewer))
    elif arm == "(e2)":
        # A PLANT (labelled): a stuck buffer never gets a Viewer on any real
        # route (e1); here a Viewer is planted on one, and its start runs.
        view, viewer = open_tab(path)
        mark(viewer)
        view.settings().set(V.SAVE_OPEN, [V.process_token(),
                                          "an older generation (planted)"])
        try:
            line = V.say_stuck(view)
            viewer.start()
            sublime.drain()
            wait_for(lambda: viewer.layout is not None, 20)
            run_for(200)
            after = err(view)
        finally:
            view.settings().erase(V.SAVE_OPEN)
        check("%s: [plant] a Viewer's start on a stuck buffer: the S-6 line "
              "stays" % tag, "restart Sublime" in line and after == line,
              "line=%r after=%r" % (line, after))
    elif arm == "(f)":
        view, viewer = open_tab(path)
        starts = len(STARTS)
        view.set_status("pdfpane_err", "PdfPane: that cross-reference does "
                        "not resolve (a past press)")
        viewer.reload()
        wait_for(lambda: viewer.disk[0] != "reloading", 20)
        run_for(500)
        check("%s: a link's line, then Viewer.reload() (no start): erased at "
              "the reload's success, as on master" % tag,
              not err(view) and len(STARTS) == starts,
              "err=%r starts=%d->%d" % (err(view), starts, len(STARTS)))
    elif arm == "(g)":
        view, viewer = open_tab(path)
        line = ("PdfPane: could not open %s -- see the console; PdfPane: "
                "Reload tries again (a line from before, planted)" % name)
        view.set_status("pdfpane_err", line)
        reloaded(252, "vouched", "314")
        wait_for(lambda: loaded(view), 20)
        run_for(200)
        check("%s: a carried start after a plugin reload: the tab's line "
              "untouched (no \"loading\" line, no erase)" % tag,
              loaded(view) and err(view) == line,
              "err=%r" % err(view))


# --------------------- batch 2 1c: every Save As save line true of its file

def head(n, name):
    return "PdfPane: your %d mark%s not in %s yet -- " % (
        n, " is" if n == 1 else "s are", name)


LEFT = "PdfPane left it as it is (see the console); Save As again"


@row(253, [("(a)", "other bytes, writable"), ("(b)", "left as it is"),
           ("(c)", "went over, no Viewer"), ("(d)", "no Viewer, same"),
           ("(e)", "a booking raise"), ("(f)", "held, then ctrl+s"),
           ("(g)", "the target's found causes"), ("(h)", "unreadable"),
           ("(i)", "from a kept tab"), ("(j)", "a mark after (a)"),
           ("(k)", "held before"), ("(l)", "read-only before")])
def _(arm, label):
    # Batch 2 1c (design.md section 1c, from review B2-1, B2-2). 1c-1: each
    # Save As outcome passes its own reason to _save_as_left, never
    # re-derived from why_unwritable ("found it unwritable" for a target
    # PdfPane chose to leave): "left", "unreadable", and after a copy that
    # went over with no Viewer, our PDF's "not open" (nothing said of the
    # target, which holds the marks); _booking_failed's "booking" of ours.
    # 1c-2: a line naming a target ends "Save As again" (status_line's
    # `target`); ours's lines unchanged. Reverts: the design's table.
    name = "thesis.pdf"
    tag = "row 253 %s %s" % (arm, label)
    path = copy_of(name, SMALL if arm in ("(c)", "(d)", "(e)") else FIXTURE)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "untouched.pdf")
    if arm in ("(a)", "(j)"):
        # Review plant 252 (o): page lines plus another program's bytes.
        AFTER_WRITE.append(lambda at: at == target and open(
            at, "ab").write(b"their own bytes, appended"))
        save_as(view, target)
        del AFTER_WRITE[:]
        first = line(view)
        if arm == "(a)":
            check("%s: a writable target holding something else: \"PdfPane "
                  "left it as it is\", not \"found it unwritable\"" % tag,
                  os.access(target, os.W_OK)
                  and first == head(1, "untouched.pdf") + LEFT,
                  "line=%r" % first)
        else:
            mark(viewer)
            run_for(200)
            check("%s: another mark: the \"left\" words stay, the count "
                  "follows" % tag, first == head(1, "untouched.pdf") + LEFT
                  and line(view) == head(2, "untouched.pdf") + LEFT,
                  "first=%r now=%r" % (first, line(view)))
    elif arm == "(b)":
        newer = os.path.join(REPO, "tests", "fixtures", "slides.pdf")
        for case in ("a build's PDF in the gap", "a 0-B truncate in the gap",
                     "a trim to 0 B over several pages"):
            reset()
            path = copy_of(name)
            view, viewer = open_tab(path)
            mark(viewer)
            target = os.path.join(folder(), "untouched.pdf")
            if case.startswith("a build"):
                AFTER_WRITE.append(lambda at, target=target: at == target
                                   and shutil.copyfile(newer, target))
            elif case.startswith("a 0-B"):
                AFTER_WRITE.append(lambda at, target=target: at == target
                                   and open(target, "wb").close())
            else:
                SHAPE[0] = SHAPES["trimmed"]
            save_as(view, target)
            del AFTER_WRITE[:]
            check("%s: %s: \"PdfPane left it as it is ...; Save As again\""
                  % (tag, case), line(view) == head(1, "untouched.pdf") + LEFT,
                  "line=%r" % line(view))
    elif arm in ("(c)", "(d)"):
        # Row 223 (f) and (g): no Viewer at the post.
        if arm == "(d)":
            os.link(path, target)
        else:
            with open(target, "wb") as fh:
                fh.write(b"his old file\n")
        AFTER_WRITE.append(lambda at: at == target and V.VIEWERS.pop(
            view.id(), None))
        save_as(view, target)
        del AFTER_WRITE[:]
        run_for(500)
        # The model's "changed on disk" box after a no-Viewer Save As: row
        # 223 (f)/(g)'s route draws it at aef3490 too (hidden there by its
        # last-case sentinel); not this item's.
        del CHANGED[:]
        if arm == "(c)":
            check("%s: \"different\", the copy went over with no Viewer: the "
                  "line names thesis.pdf (\"not open\"), nothing names "
                  "untouched.pdf, which holds the mark" % tag,
                  annots(target) == annots(SMALL) + 1
                  and line(view) == "PdfPane: %s is not open in this tab -- "
                  "your 1 mark is kept in it; PdfPane: Reload tries again"
                  % name and "untouched" not in line(view),
                  "line=%r target marks=%d" % (line(view), annots(target)))
        else:
            # Since batch 3 F-1 (row 256): the kept copy is the only remedy,
            # and the save line carries C-7's instruction.
            copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
                      if n.startswith("pdfpane-saveas-")]
            check("%s: \"same\" (C-7's line): the save line is the kept "
                  "copy's instruction (F-1)" % tag, len(copies) == 1
                  and line(view) == copy_kept_line(name, copies[0]),
                  "line=%r" % line(view))
    elif arm == "(e)":
        # Row 223 (d): the bookkeeping after the copy-over raises.
        with open(target, "wb") as fh:
            fh.write(b"his old file\n")

        def book(records):
            raise RuntimeError("planted (the probe): in the booking")
        viewer._book = book
        try:
            save_as(view, target)
        finally:
            delattr(viewer, "_book")
        run_for(500)
        check("%s: a booking raise after the copy went over: thesis.pdf's "
              "\"could not finish updating the tab\" line, \"save again\""
              % tag, line(view) == head(1, name) + "PdfPane could not finish "
              "updating the tab after the Save As (see the console); save "
              "again", "line=%r" % line(view))
    elif arm == "(f)":
        # Row 223 (a)'s route with a reader's lock: another program opens
        # the target at the post, sharing reading only, so the copy cannot
        # go over it (_copy_not_over) and the target's cause is "held".
        # (Held BEFORE the Save As -- review plant 252 (h) -- Sublime's own
        # write fails and the target is "left", 1c (a)/(b)'s words.)
        shutil.copy(SMALL, target)
        marks, tmarks = annots(path), annots(target)
        AFTER_WRITE.append(lambda at: at == target and another_program(
            target))
        try:
            save_as(view, target)
        finally:
            del AFTER_WRITE[:]
            release_others()
        first = line(view)
        console(lambda: (ctrl_s(view), run_for(2500)))
        # The target holds what Sublime's write left there, not a PDF:
        # mutool cannot read it (-1). Until class-1 (B) annotations() read
        # mutool's failure as "no annotations", and this compared that 0
        # with the copy's own 0 (tmarks).
        check("%s: a held target: \"close it there, then Save As again\"; "
              "ctrl+s writes the mark into thesis.pdf, the target none, and "
              "the line goes" % tag, first == head(1, "untouched.pdf")
              + "the last save attempt found it open in another program; "
              "close it there, then Save As again"
              and annots(path) == marks + 1 and tmarks == 0
              and annots(target) == -1 and not line(view),
              "first=%r now=%r target=%r" % (first, line(view),
                                             annots(target)))
    elif arm == "(g)":
        for case in ("read-only", "an existing target deleted in the gap"):
            reset()
            path = copy_of(name)
            view, viewer = open_tab(path)
            mark(viewer)
            target = os.path.join(folder(), "untouched.pdf")
            shutil.copy(SMALL, target)
            if case == "read-only":
                AFTER_WRITE.append(lambda at, target=target: at == target
                                   and read_only(target))
                want = ("the last save attempt found it read-only; clear "
                        "that, then Save As again")
            else:
                AFTER_WRITE.append(lambda at, target=target: at == target
                                   and os.unlink(target))
                want = ("the last save attempt found it deleted or moved; "
                        "Save As again")
            try:
                save_as(view, target)
            finally:
                del AFTER_WRITE[:]
                if os.path.exists(target):
                    writable(target)
            check("%s: %s: the target's \"Save As again\" form" % (tag, case),
                  line(view) == head(1, "untouched.pdf") + want,
                  "line=%r" % line(view))
    elif arm == "(h)":
        # Row 247 (r)'s plant: the target cannot be read at the post.
        target = os.path.join(folder(), "copy.pdf")
        real = savenet.only_page_lines

        def unreadable(at, *args, **kwargs):
            if at == target:
                raise PermissionError(13, "Permission denied (the probe)", at)
            return real(at, *args, **kwargs)
        savenet.only_page_lines = unreadable
        try:
            save_as(view, target)
        finally:
            savenet.only_page_lines = _only_page_lines
        check("%s: the target unreadable: \"could not read it to check the "
              "Save As\"" % tag, line(view) == head(1, "copy.pdf")
              + "PdfPane could not read it to check the Save As (see the "
              "console); Save As again", "line=%r" % line(view))
    elif arm in ("(k)", "(l)"):
        # Review3 C-1, its plant 254: a target already held (a viewer's
        # lock, Acrobat's kind) or read-only BEFORE the Save As: Sublime's
        # own write fails there and PdfPane leaves it -- but the line says
        # what stopped it, which stops a Save As again while it holds.
        shutil.copy(SMALL, target)
        if arm == "(k)":
            held_by_another(target)
            want = ("the last save attempt found it open in another program; "
                    "close it there, then Save As again")
        else:
            read_only(target)
            want = ("the last save attempt found it read-only; clear that, "
                    "then Save As again")
        try:
            save_as(view, target)
        finally:
            release_others()
            writable(target)
        check("%s: the target's found cause, not \"left\"" % tag,
              line(view) == head(1, "untouched.pdf") + want,
              "line=%r" % line(view))
    else:
        # The review's class-3 "not open" arm: a Save As from a kept tab.
        viewer.close()                  # kept: no Viewer, its mark held
        save_as(view, os.path.join(folder(), "copy.pdf"))
        check("%s: a Save As from a kept tab holding a mark: the line names "
              "thesis.pdf (\"not open in this tab\"), never the target" % tag,
              line(view) == "PdfPane: %s is not open in this tab -- your 1 "
              "mark is kept in it; PdfPane: Reload tries again" % name,
              "line=%r" % line(view))


# ------------------- batch 3 (b): a status value is one line (B-1)

RIG_F_STDERR = ("warning: trying to repair broken xref\n"
                "warning: repairing PDF document\n"
                "error: cannot find page tree")


def no_newline_anywhere(view):
    """Every status key of every view of `view`'s buffer: (key, value) of
    any value with a newline."""
    return [(k, v) for other in view.buf.views for k, v in other.status.items()
            if "\n" in str(v)]


@row(255, [("(b1)", "rig F's heir"), ("(b2)", "a render error"),
           ("(b3)", "a one-line error")])
def _(arm, label):
    # Batch 3 (b), rule B-1 (design.md (b)): a tool's text reaches the bar
    # through declined.reason -- " (<text>)" for one line of at most 100
    # characters, else " -- see the console" -- and the full text goes to
    # the console; a failed load with an on_error handler erases the
    # `pdfpane` key, and the handler writes the tab's own line (rig F: a
    # heir's `pdfpane` held mutool's raw multi-line stderr, whose first line
    # hid every key after it). Row 71-style, every status value any row
    # writes is checked for a newline at the end (NEWLINES). Reverts: B1's
    # raw say ((b1)); B2 raw ((b2)); the helper always dropping the text
    # ((b3)).
    name = "thesis.pdf"
    tag = "row 255 %s %s" % (arm, label)
    if arm == "(b1)":
        def damaged(pdf, password=None, **counted):
            raise R.DamagedDocument(RIG_F_STDERR)
        path = copy_of("k.pdf")
        view, viewer = open_tab(path)
        mark(viewer)
        heir = clone(view)
        BACKEND.geometry = damaged
        try:
            printed = console(lambda: (close(view, "nein"), wait_for(
                lambda: not heir.valid or err(heir)), run_for(500)))
        finally:
            del BACKEND.geometry
        check("%s: the heir's load fails on a three-line stderr: `pdfpane` "
              "erased, `pdfpane_err` is _kept's line, no status value with a "
              "newline, the full stderr on the console" % tag,
              is_kept(heir) and heir.get_status("pdfpane") == ""
              and err(heir) == "PdfPane: could not open k.pdf -- see the "
              "console; PdfPane: Reload tries again"
              and not no_newline_anywhere(heir) and RIG_F_STDERR in printed,
              "pdfpane=%r err=%r newlines=%r" % (
                  heir.get_status("pdfpane"), err(heir),
                  no_newline_anywhere(heir)))
    else:
        text = ("Syntax Error (1234): Illegal character <2f> in hex string"
                if arm == "(b3)" else "cannot render page 1\nzlib error")

        def failing(*args, **kwargs):
            raise R.RendererError(text)
        BACKEND.render = failing
        try:
            path = copy_of(name, SMALL)
            printed = console(lambda: None)
            view, viewer = open_tab(path)
            wait_for(lambda: err(view), 20)
            run_for(500)
        finally:
            del BACKEND.render
        line = err(view)
        want = (" (%s)" % text) if arm == "(b3)" else " -- see the console"
        check("%s: a render batch raising %s: \"could not draw page(s) ...%s\""
              % (tag, "one line" if arm == "(b3)" else "two lines", want),
              line.startswith("PdfPane: could not draw page(s) ")
              and line.endswith(want) and "\n" not in line,
              "err=%r" % line)


# ------------- batch 3 (f): where the kept copy is the only remedy (F-1)

def copy_kept_line(named, copy, holds="this tab's page text"):
    return ("PdfPane: %s holds %s -- your annotated PDF is in %s: close this "
            "tab without saving, copy that file over %s, then reopen it"
            % (named, holds, copy, named))


@row(256, [("(f1)", "a hard link, the Viewer dropped"),
           ("(f2)", "a hard link, the copy-over failing"),
           ("(f3)", "a hard link, the copy over"),
           ("(f4)", "a hard link that cannot be read")])
def _(arm, label):
    # Batch 3 (f), rule F-1 (rig (6)(d), 4/4): a Save As onto a hard link
    # of the PDF writes the page text through it; where C-7's instruction
    # (copy the kept PDF over it) is the only remedy, the save line -- the
    # visible key -- carries it ("copy kept"), naming the file and the
    # copy, never "Reload, then Save As again", which cannot bring it back.
    # Reverts: the branches' "left" ((f1)); _copy_not_over's target cause
    # ((f2)).
    name = "nd.pdf"
    tag = "row 256 %s %s" % (arm, label)
    path = copy_of(name, SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    target = os.path.join(folder(), "link.pdf")
    os.link(path, target)
    undo = (lambda: None)
    if arm == "(f1)":
        AFTER_WRITE.append(lambda at: at == target and V.VIEWERS.pop(
            view.id(), None))
    elif arm == "(f2)":
        undo = copy_over_fails("at the open")
    elif arm == "(f4)":
        # Row 247 (r)'s plant (2-A): the target's own read raises; ours,
        # read by its path, holds the page text (_what_it_holds).
        real = savenet.only_page_lines

        def unreadable(at, *args, **kwargs):
            if at == target:
                raise PermissionError(13, "Permission denied (the probe)", at)
            return real(at, *args, **kwargs)
        savenet.only_page_lines = unreadable
        undo = lambda: setattr(savenet, "only_page_lines", _only_page_lines)
    try:
        save_as(view, target)
    finally:
        undo()
        del AFTER_WRITE[:]
    run_for(500)
    # Sublime's own box after these alias routes (row 223 (f)/(g), 222 (g)
    # at master too): not this item's.
    del CHANGED[:]
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    if arm == "(f3)":
        check("%s: the copy went over the PDF through the link (a Viewer): "
              "no save line about it, the marks booked" % tag,
              not line(view) and annots(path) == annots(SMALL) + 1,
              "line=%r" % line(view))
        return
    copy = copies[0] if len(copies) == 1 else "?"
    check("%s: nd.pdf holds the page text: the save line is the kept "
          "copy's instruction, naming the copy and nd.pdf, no \"Save As "
          "again\"" % tag, read(path).startswith(b"\n")
          and line(view) == copy_kept_line(name, copy)
          and "Save As again" not in line(view),
          "line=%r" % line(view))


# ------- batch 3 (c), Option S: the last Save As's target, and this save

def saveas_line(view):
    return view.get_status("pdfpane_saveas")


@row(257, [("(c1)", "Overwrite on the W box"), ("(c2)", "a ctrl+s later"),
           ("(c3)", "a Save As that landed")])
def _(arm, label):
    # Batch 3 (c), Option S (design.md (c); rig C2): a Save As onto a
    # read-only target fails; the post puts the tab back on its PDF; the W
    # box's Overwrite retries the save -- of the tab, now named c2.pdf -- so
    # the marks go into c2.pdf and ro2.pdf stays as it was. At that save's
    # finish the carried Save As line says both facts and how to put the
    # marks in ro2.pdf. True whatever started the save. Reverts: the
    # carry's plain "still kept" line ((c1), (c2)); the fact said without a
    # left target ((c3)).
    path = copy_of("c2.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    marks = annots(path)
    target = os.path.join(folder(), "ro2.pdf")
    want = ("PdfPane: the last Save As did not write ro2.pdf (read-only) -- "
            "this save wrote your marks into c2.pdf; to put them in ro2.pdf, "
            "clear that, then Save As again")
    tag = "row 257 %s %s" % (arm, label)
    if arm == "(c3)":
        save_as(view, target)
        mark(viewer)
        menu_save(view)
        run_for(2500)
        check("%s: a Save As that landed, then a save: the carry as before, "
              "no target fact" % tag,
              "did not write" not in saveas_line(view),
              "saveas=%r" % saveas_line(view))
        return
    shutil.copy(SMALL, target)
    read_only(target)
    try:
        if arm == "(c1)":
            W_ANSWER[0] = "overwrite"       # the model's W: a new save
            printed = console(lambda: save_as(view, target))
        else:
            printed = console(lambda: save_as(view, target))
            first = line(view)
            run_for(3600 * 1000)            # an hour later
            printed += console(lambda: (ctrl_s(view), run_for(2500)))
    finally:
        W_ANSWER[0] = "abbrechen"
        writable(target)
    run_for(500)
    said = saveas_line(view)
    check("%s: ro2.pdf untouched, the marks in c2.pdf; the Save As line says "
          "both facts and the way to ro2.pdf" % tag,
          annots(target) == annots(SMALL) and annots(path) == marks + 1
          and said.startswith(want), "saveas=%r" % said)


# --------- batch 3 (a), A-1: a new load start ends the old Viewer's disk line

BROKEN = b"%PDF-1.4\nnot a document at all\n%%EOF\n"


def disk_of(view):
    return (view.get_status("pdfpane_disk"),
            bool(view.settings().get("pdf_pane_disk_changed")))


@row(258, [("(a1)", "the old disk line, then a heir's Reload"),
           ("(a2)", "gone_line, the file back"), ("(a3)", "a carried start"),
           ("(a4)", "a Viewer's own Reload"), ("(a5)", "the new load fails")])
def _(arm, label):
    # Batch 3 (a), rule A-1 (design.md (a); attack.md: sound): a new
    # Viewer's load start, at 2-a's site (Viewer._end_old_lines), erases the
    # previous Viewer's disk line and its setting (`pdfpane_disk`,
    # `pdf_pane_disk_changed`) on every view of the buffer, a clone with no
    # place included, no stuck exception; the carried start keeps its
    # declined lines. Rig F/G: the old line stood beside "loading x.pdf...".
    # Reverts: no A-1 ((a1)); A-1 on live_places only ((a2)); A-1 before
    # _start_carried ((a3)).
    name = "thesis.pdf"
    tag = "row 258 %s %s" % (arm, label)
    if arm == "(a3)":
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        other = clone(view)
        L.on_clone(other)
        viewer.place(other)             # the line reaches it too
        world_activate(view)
        replaced(path)
        tick(viewer)
        before = disk_of(view), disk_of(other)
        reloaded(258, "vouched", "314")
        wait_for(lambda: loaded(view), 20)
        run_for(300)
        # The carried _enter says the line again on its places; a clone the
        # new generation has no place for yet keeps the old one -- the same
        # carried state (attack (a)).
        after = disk_of(view), disk_of(other)
        check("%s: a declined tab across a plugin reload: its disk line and "
              "setting stand, on the tab and on a clone with no place yet"
              % tag, before[0][0] and before[0][1] and before[1][0]
              and after == before,
              "before=%r after=%r" % (before, after))
        return
    path = copy_of(name)
    view, viewer = open_tab(path)
    mark(viewer)
    clones = [clone(view), clone(view)]
    for other in clones:
        L.on_clone(other)
        viewer.place(other)             # the old Viewer's places
    if arm == "(a4)":
        rewritten(path, BROKEN)
        tick(viewer)
        tick(viewer)
        wait_for(lambda: viewer.disk[0] != "reloading", 20)
        run_for(300)
        said = disk_of(view)
        rewritten(path, read(FIXTURE))
        BACKEND.gate.clear()
        try:
            viewer.reload()
            sublime.drain()
            during = disk_of(view), disk_of(clones[0])
        finally:
            BACKEND.gate.set()
        wait_for(lambda: viewer.disk[0] != "reloading", 20)
        check("%s: the line erased as the Viewer's own Reload starts "
              "(RELOADING, as on master)" % tag, said[0]
              and during == (("", False), ("", False)),
              "said=%r during=%r" % (said, during))
        return
    if arm == "(a2)":
        os.unlink(path)
    else:
        rewritten(path, BROKEN)
    tick(viewer)
    tick(viewer)
    wait_for(lambda: viewer.disk[0] != "reloading", 20)
    run_for(300)
    old = [disk_of(v) for v in [view] + clones]
    heir = clones[0]
    close(view, "nein")                     # the clone the heir, kept
    wait_for(lambda: err(heir) or loaded(heir), 20)
    run_for(300)
    kept = is_kept(heir)
    with open(path, "wb") as fh:
        fh.write(BROKEN if arm == "(a5)" else read(FIXTURE))
    later = os.path.getmtime(path) + 60
    os.utime(path, (later, later))
    BACKEND.gate.clear()
    try:
        if arm == "(a2)":
            activate(heir)                  # Q-ACT's retry
        else:
            reload_tab(heir)
        sublime.drain()
        during = [disk_of(v) for v in clones]
        bar = heir.get_status("pdfpane")
    finally:
        BACKEND.gate.set()
    if arm == "(a5)":
        wait_for(lambda: "could not open" in err(heir), 20)
    else:
        wait_for(lambda: loaded(heir), 20)
    run_for(300)
    if arm == "(a5)":
        check("%s: the new load fails: _kept's fresh \"could not open\" "
              "stands, no disk line" % tag,
              kept and err(heir).startswith("PdfPane: could not open")
              and disk_of(heir) == ("", False),
              "err=%r disk=%r" % (err(heir), disk_of(heir)))
        return
    check("%s: the old line on every view %r, then the heir's load starts: "
          "no disk line or setting on the heir or the other clone, the bar "
          "\"loading %s...\"" % (tag, [o[0][:30] for o in old], name),
          all(o[0] for o in old) and kept
          and during == [("", False), ("", False)]
          and bar == "PdfPane: loading %s..." % name,
          "old=%r during=%r bar=%r" % (old, during, bar))


# ------- batch 3 (d), D-1: why_unwritable asks Windows as `holds` does

@row(259, [("(d4)", "a plain save of a held PDF"),
           ("(d5)", "the cause read after PdfPane's own hold"),
           ("(s)", "a stuck tab resting at its held PDF")])
def _(arm, label):
    # Batch 3 (d), D-1 (the rig confirmed H-d: in the plugin host open(p,
    # 'r+b') raises PermissionError errno 13, winerror None, for a held
    # file and a read-only one alike; _winapi.CreateFile gives 32 vs 5):
    # on Windows why_unwritable probes through CreateFile (read and write,
    # sharing all) and releases at once. (d3) is row 253 (k), now on it.
    # (d4) a plain save of a PDF another program holds: "open in another
    # program; close it there, then save again". (d5) a refusal under
    # PdfPane's own IX hold, W's Overwrite clearing the attribute: the
    # cause read after the release says "writable now", never "open in
    # another program" about PdfPane itself. (s) the attack's class 1: a
    # stuck tab resting at its PDF that a dying generation's hold still
    # holds says "restart Sublime" whatever the mark count. Reverts: the
    # opener-based probe ((d4), and 253 (k)); the cause read before the
    # release ((d5)); the mark count deciding ((s)).
    name = "thesis.pdf"
    tag = "row 259 %s %s" % (arm, label)
    path = copy_of(name)
    view, viewer = open_tab(path)
    if arm == "(d4)":
        mark(viewer)
        another_program(path)           # a viewer's lock, Acrobat's kind
        try:
            console(lambda: (ctrl_s(view), run_for(2500)))
        finally:
            release_others()
        check("%s: \"open in another program; close it there, then save "
              "again\"" % tag, line(view) == "PdfPane: your 1 mark is not "
              "in %s yet -- the last save attempt found it open in another "
              "program; close it there, then save again" % name,
              "line=%r" % line(view))
    elif arm == "(d5)":
        mark(viewer)
        read_only(path)
        AFTER_WRITE.append(lambda at, path=path: writable(path))
        try:
            printed = console(lambda: (menu_save(view), run_for(2500)))
        finally:
            writable(path)
        check("%s: a refusal at IX's hold over a read-only PDF, the attribute "
              "cleared before the post: \"writable now\", never \"open in "
              "another program\"" % tag,
              "writable now" in line(view)
              and "open in another program" not in printed + line(view),
              "line=%r" % line(view))
    else:
        # A refusal at IX (its divert could not be made: "noroom", no mark),
        # its post withheld past a plugin reload: the dying generation's
        # hold is never released (S-3, K-2).
        real_divert = L._divert
        L._divert = lambda *a, **k: False
        try:
            menu_save(view, withhold_post=True)
        finally:
            L._divert = real_divert
        held = list(WINAPI.open_handles(path))
        reloaded(259, "vouched", "314")
        stuck = V.stuck(view)
        line_now = err(view)
        hook(view, "on_post_save")          # the late post, a stuck one's
        run_for(500)
        still = list(WINAPI.open_handles(path))
        check("%s: stuck, its PDF still held, no mark: \"restart Sublime\", "
              "not \"close this tab and open the PDF again\"" % tag,
              held and stuck and still and line_now == (
                  "PdfPane: %s was being saved when PdfPane reloaded -- "
                  "restart Sublime: that save still holds %s until then"
                  % (name, name)),
              "held=%r stuck=%s line=%r" % (held, stuck, line_now))
        for handle in still:                # the process exits: let go
            WINAPI.CloseHandle(handle)
        close(view, answer="nein")
        run_for(500)


# ------------- batch 3 review S-1: Option S only of another file

@row(260, [("(same)", "a hard link"), ("(unknown)", "9p, unknown identity")])
def _(arm, label):
    # Batch 3 review S-1 (its plant 258 (a)): a Save As onto a hard link of
    # a read-only c.pdf is refused; he clears it and saves; the mark goes
    # into c.pdf, which IS alias.pdf -- Option S's "the last Save As did not
    # write alias.pdf ..." would be false. The carry asks identity_answer:
    # the target fact only for "different"; nothing of the target for
    # "same", and for "unknown" (9p) nothing either. Revert: the identity
    # check removed.
    tag = "row 260 %s %s" % (arm, label)
    path = copy_of("c.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    alias = os.path.join(os.path.dirname(path), "alias.pdf")
    os.link(path, alias)
    if arm == "(unknown)":
        NINEP.update((alias, path))
    read_only(path)
    try:
        save_as(view, alias)
    finally:
        writable(path)
    first = line(view)
    before = annots(alias)
    try:
        console(lambda: (ctrl_s(view), run_for(2500)))
    finally:
        NINEP.clear()
    said = view.get_status("pdfpane_saveas")
    check("%s: the save line named alias.pdf read-only; the ctrl+s wrote the "
          "mark into c.pdf, which is alias.pdf: the carried line says nothing "
          "of alias.pdf not being written" % tag,
          "not in alias.pdf yet" in first and annots(alias) == before + 1
          and "did not write alias.pdf" not in said,
          "first=%r saveas=%r" % (first, said))


# --------- batch 3 review S-2: PdfPane's own sentence passes whole

UNC_SENTENCE = ("cannot use the UNC path \\\\server\\share\\papers\\k.pdf from "
                "WSL: map it to a drive letter, or copy the PDF somewhere "
                "local.")
WSL_SENTENCE = ("/home/franz/thesis/chapters/intro.tex lives inside WSL; a "
                "distro name is needed to build the \\\\wsl.localhost path "
                "Windows can open.")


@row(261, [("(u)", "a UNC load failure"), ("(w)", "SyncTeX's WSL line")])
def _(arm, label):
    # Batch 3 review S-2 (its plants 258 (u), (w)): B-1's 100-character cap
    # is for a tool's text; PdfPane's own one-line sentences (renderer.Said)
    # carry the cause and the remedy and pass whole. (u) a kept tab whose
    # load fails on the UNC sentence: _kept's line carries it in place of
    # "see the console; PdfPane: Reload tries again", whose remedy cannot
    # help. (w) inverse search's WSL sentence on the bar. Reverts: _kept
    # ignoring the mark ((u)); reason() capping a marked text ((w)).
    tag = "row 261 %s %s" % (arm, label)
    if arm == "(u)":
        def unc(pdf, password=None, **counted):
            raise R.Said(UNC_SENTENCE)
        path = copy_of("k.pdf")
        view = restored(path, 1)
        BACKEND.geometry = unc
        try:
            printed = console(lambda: (rebuilt(), wait_for(
                lambda: "could not open" in err(view), 20), run_for(200)))
        finally:
            del BACKEND.geometry
        check("%s: the tab's line is PdfPane's own sentence, its remedy "
              "included; nothing in `pdfpane`, the console has it too" % tag,
              len(UNC_SENTENCE) > 100 and err(view) == "PdfPane: could not "
              "open k.pdf -- %s" % UNC_SENTENCE
              and view.get_status("pdfpane") == "" and UNC_SENTENCE in printed,
              "err=%r" % err(view))
    else:
        path = copy_of("w.pdf", SMALL)
        view, viewer = open_tab(path)

        def lookup(*args, **kwargs):
            raise R.Said(WSL_SENTENCE)
        viewer._lookup_source = lookup
        try:
            viewer._run_inverse(viewer.doc_gen, 0, 1.0, 1.0)
            sublime.drain()
            run_for(100)
        finally:
            del viewer._lookup_source
        bar = view.get_status("pdfpane_sync")
        check("%s: \"SyncTeX failed (<path> lives inside WSL; a distro name "
              "is needed ...)\" on the bar, whole" % tag,
              len(WSL_SENTENCE) > 100
              and bar == "PdfPane: SyncTeX failed (%s)" % WSL_SENTENCE,
              "bar=%r" % bar)


# ------------- batch 4 (Q), Q-1: what a file holds only from a read of it

@row(262, [("(q1)", "a held target, its reads refused"),
           ("(q2)", "a read-only byte copy"),
           ("(q3)", "page text and a writer's bytes"),
           ("(q4)", "the copy-over failing, the read refused")])
def _(arm, label):
    # Batch 4 (Q), rule Q-1 (design.md (Q), class 1): a Save As line says
    # what a file holds only from a read of it, else "could not be read".
    # Every existing not-landed target takes its line from _what_it_holds,
    # each file read by its own path -- "holds something other than the
    # tab's pages" was said of whole PDFs never opened (only_page_lines
    # fails a whole PDF on its stat alone); a "different" target byte-equal
    # to ours is "holds a PDF that PdfPane did not write", never "still
    # holds your PDF"; _copy_not_over's refused read is "could not be read
    # -- do not rely on it", never "incomplete". Reverts: the "different"
    # sentence restored ((q1)); "untouched" said of a "different" target
    # ((q2)); the OSError read as "incomplete" ((q4)). (q3) is the pin.
    tag = "row 262 %s %s" % (arm, label)
    ours = {"(q1)": "b.pdf", "(q2)": "c.pdf", "(q3)": "e.pdf",
            "(q4)": "f.pdf"}[arm]
    path = copy_of(ours, SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    tname = {"(q1)": "held.pdf", "(q2)": "ro.pdf", "(q3)": "rw.pdf",
             "(q4)": "target.pdf"}[arm]
    target = os.path.join(folder(), tname)
    undo = []
    if arm in ("(q1)", "(q2)"):
        shutil.copy(path, target)       # a byte copy of the PDF
    if arm == "(q1)":
        # FileShare None: Sublime's write refused, and every read of it.
        another_program(target)

        def refused(at, *args, **kwargs):
            if at == target:
                raise PermissionError(13, "Permission denied (the probe)", at)
            return open(at, *args, **kwargs)
        savenet.open = refused
        undo += [release_others, lambda: delattr(savenet, "open")]
    elif arm == "(q2)":
        read_only(target)
        undo.append(lambda: writable(target))
    elif arm == "(q3)":
        AFTER_WRITE.append(lambda at: at == target and open(
            at, "ab").write(b"a writer's own 25 bytes!!"))
    else:
        with open(target, "wb") as fh:
            fh.write(b"his old file\n")
        undo.append(copy_over_fails("at the open"))
        real, calls = savenet.only_page_lines, []

        def second_refused(at, *args, **kwargs):
            if at == target:
                calls.append(at)
                if len(calls) > 1:
                    raise PermissionError(13, "Permission denied (the probe)",
                                          at)
            return real(at, *args, **kwargs)
        savenet.only_page_lines = second_refused
        undo.append(lambda: setattr(savenet, "only_page_lines",
                                    _only_page_lines))
    try:
        said = save_as(view, target)
    finally:
        for step in undo:
            step()
        del AFTER_WRITE[:]
    copies = [os.path.join(TEMP, n) for n in os.listdir(TEMP)
              if n.startswith("pdfpane-saveas-")]
    copy = copies[0] if len(copies) == 1 else "?"
    c6 = view.get_status("pdfpane_saveas")
    want = {
        "(q1)": "PdfPane: held.pdf could not be read; b.pdf still holds your "
                "PDF -- PdfPane did not write it; your annotated PDF from "
                "this Save As is in %s" % copy,
        "(q2)": "PdfPane: ro.pdf holds a PDF that PdfPane did not write; "
                "c.pdf still holds your PDF -- PdfPane did not write it; your "
                "annotated PDF from this Save As is in %s" % copy,
        "(q3)": "PdfPane: rw.pdf holds something else; e.pdf still holds "
                "your PDF -- PdfPane did not write it; your annotated PDF "
                "from this Save As is in %s" % copy,
    }.get(arm)
    if arm == "(q4)":
        check("%s: the copy-over failed and the target's read was refused: "
              "\"could not be read -- do not rely on it\", never "
              "\"incomplete\"" % tag,
              "target.pdf could not be read -- do not rely on it" in c6
              and "incomplete" not in c6, "c6=%r" % c6)
        return
    check("%s: the C-6 line from a read of each file" % tag,
          c6 == want and "other than the tab" not in c6,
          "c6=%r" % c6)


# ------- batch 4 (S1b): Overwrite after a Save As onto a hard link; (M)

@row(263, [("(s1)", "a hard link of a read-only PDF, Overwrite"),
           ("(m1)", "ctrl+s on a held PDF")])
def _(arm, label):
    # Batch 4 (S1b), a pin (design.md (S1b), the rig 5/5): a Save As onto a
    # hard link of a read-only PDF fails; W's Overwrite starts a new plain
    # save of the PDF the post put the tab back on; its flush fails
    # (read-only) and the save is refused UNDER IX's hold, so Sublime's
    # write after it clears the attribute meets PdfPane's own handle (U:
    # "used by another process"); the post releases it and says "writable
    # now". Every line true, the PDF unchanged, and a ctrl+s then writes the
    # mark once. (M) m1: ctrl+s on a PDF another program holds says the
    # held line and starts no save (D-1: why_unwritable sees the hold, so
    # the command refuses before Sublime's own pre-check could open its
    # Save As dialog, as master's did). Reverts: the retry not refused
    # under IX ((s1)); why_unwritable on the built-in open ((m1)).
    tag = "row 263 %s %s" % (arm, label)
    path = copy_of("s1.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    marks = annots(path)
    if arm == "(m1)":
        another_program(path)           # Acrobat's kind of lock
        del LOG[:]
        try:
            ctrl_s(view)
            run_for(500)
        finally:
            release_others()
        check("%s: the held line, and no save started" % tag,
              "save" not in view.commands and not any(
                  e[0] == "pre" for e in LOG)
              and line(view) == "PdfPane: your 1 mark is not in s1.pdf yet "
              "-- the last save attempt found it open in another program; "
              "close it there, then save again",
              "commands=%r log=%r line=%r" % (view.commands[-3:], LOG[:3],
                                              line(view)))
        return
    link = os.path.join(os.path.dirname(path), "link1.pdf")
    os.link(path, link)
    before = read(path)
    read_only(path)
    at_write = []

    def at_the_write(at):
        gap = V.SAVES.get(view.buf.bid)
        at_write.append((os.path.basename(at or ""),
                         bool(gap and gap.holds),
                         bool(WINAPI.open_handles(path))))
    AFTER_WRITE.append(at_the_write)
    W_ANSWER[0] = "overwrite"
    try:
        printed = console(lambda: save_as(view, link))
    finally:
        W_ANSWER[0] = "abbrechen"
        del AFTER_WRITE[:]
        writable(path)
    lines = [m for m in printed.splitlines() if m.startswith("PdfPane: ")
             and ("s1.pdf" in m)]
    order = ["still holds your PDF", "found it read-only; clear that, then "
             "save again", "is writable now"]
    seen = [next((i for i, m in enumerate(lines) if w in m), None)
            for w in order]
    unchanged = read(path) == before
    console(lambda: (ctrl_s(view), run_for(2500)))
    check("%s: the retry's write met PdfPane's own IX hold; the three lines "
          "in order; the PDF unchanged; then ctrl+s writes the mark once"
          % tag, len(at_write) >= 2 and at_write[1][1] and at_write[1][2]
          and None not in seen and seen == sorted(seen) and unchanged
          and annots(path) == marks + 1 and unwritten(view) == 0,
          "at_write=%r seen=%r unchanged=%s marks %d->%d" % (
              at_write, seen, unchanged, marks, annots(path)))


# ------------- batch 4 (P-1): a kept copy on the bar as %TEMP%\<leaf>

@row(264, [("(p1)", "every line naming a kept copy"),
           ("(p2)", "a copy outside TEMP"),
           ("(p3)", "TMPDIR elsewhere than %TEMP%")])
def _(arm, label):
    # Batch 4, P-1 (his eye, rig (f) at 1,920 px: the second line was cut
    # inside its path): on Windows the bar names a kept copy in the TEMP
    # folder %TEMP%\pdfpane-saveas-....pdf -- C-6's, C-7's, F-1's save line,
    # (c)-S's pointer -- and the console keeps the full path. V.temp_named
    # says yes here (the model's Windows). Reverts: the full path on the bar
    # ((p1)); %TEMP% without the folder test ((p2)); the folder taken from
    # tempfile.gettempdir(), which prefers TMPDIR, not from TEMP ((p3)).
    # The kept copy goes to tempfile.gettempdir() (TEMP here); the TEMP
    # variable names that folder in (p1) and (p2), another one or none in
    # (p3) -- the TMPDIR (or TMP) a Windows user set, or a TEMP unset.
    tag = "row 264 %s %s" % (arm, label)
    real_named = V.temp_named
    V.temp_named = lambda: True
    real_temp = os.environ.get("TEMP")
    os.environ["TEMP"] = TEMP
    try:
        if arm == "(p3)":
            path = copy_of("p3.pdf", SMALL)
            view, viewer = open_tab(path)
            mark(viewer)
            target = os.path.join(folder(), "target.pdf")
            with open(target, "wb") as fh:
                fh.write(b"his old file\n")
            os.environ["TEMP"] = folder()       # %TEMP% is another folder
            undo = copy_over_fails("at the open")
            try:
                printed = console(lambda: save_as(view, target))
            finally:
                undo()
            bar = view.get_status("pdfpane_saveas")
            full = os.path.join(TEMP, "pdfpane-saveas-")
            check("%s: a copy in tempfile's folder, which is not %%TEMP%%, "
                  "keeps its full path on the bar" % tag,
                  full in bar and "%TEMP%" not in bar and full in printed,
                  bar[-120:])
            kept = os.path.join(TEMP, "pdfpane-saveas-x.pdf")
            line = "PdfPane: your annotated PDF is kept in %s" % kept
            del os.environ["TEMP"]
            check("%s: with TEMP unset nothing is shortened" % tag,
                  V.bar_text(line, kept) == line, V.bar_text(line, kept))
            return
        if arm == "(p2)":
            elsewhere = os.path.join(folder(), "pdfpane-saveas-x.pdf")
            line = "PdfPane: your annotated PDF is kept in %s" % elsewhere
            check("%s: a copy outside the TEMP folder keeps its full path"
                  % tag, V.bar_text(line, elsewhere) == line,
                  V.bar_text(line, elsewhere))
            return
        shown, printed_all = {}, ""
        # C-6: the copy-over fails over an existing different file.
        path = copy_of("c6.pdf", SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(folder(), "target.pdf")
        with open(target, "wb") as fh:
            fh.write(b"his old file\n")
        undo = copy_over_fails("at the open")
        try:
            printed_all += console(lambda: save_as(view, target))
        finally:
            undo()
        shown["C-6"] = view.get_status("pdfpane_saveas")
        # C-7 and F-1: no Viewer, a hard link ("same").
        reset()
        V.temp_named = lambda: True
        path = copy_of("c7.pdf", SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        link = os.path.join(folder(), "link.pdf")
        os.link(path, link)
        AFTER_WRITE.append(lambda at: at == link and V.VIEWERS.pop(
            view.id(), None))
        printed_all += console(lambda: save_as(view, link))
        del AFTER_WRITE[:]
        del CHANGED[:]                  # the no-Viewer route's box (row 223)
        shown["C-7"] = view.get_status("pdfpane_saveas")
        shown["F-1"] = view.get_status("pdfpane_save")
        # (c)-S: a Save As left onto a read-only file, then a save.
        reset()
        V.temp_named = lambda: True
        path = copy_of("c2.pdf", SMALL)
        view, viewer = open_tab(path)
        mark(viewer)
        target = os.path.join(folder(), "ro2.pdf")
        shutil.copy(SMALL, target)
        read_only(target)
        try:
            printed_all += console(lambda: save_as(view, target))
        finally:
            writable(target)
        printed_all += console(lambda: (ctrl_s(view), run_for(2500)))
        shown["S"] = view.get_status("pdfpane_saveas")
        short = "%TEMP%\\pdfpane-saveas-"
        full = os.path.join(TEMP, "pdfpane-saveas-")
        ok = all(short in v and full not in v for v in shown.values())
        check("%s: C-6, C-7, F-1 and (c)-S name the copy %%TEMP%%\\<leaf> on "
              "the bar; the console names its full path" % tag,
              ok and full in printed_all,
              "%r" % {k: v[-90:] for k, v in shown.items()})
    finally:
        V.temp_named = real_named
        if real_temp is None:
            os.environ.pop("TEMP", None)
        else:
            os.environ["TEMP"] = real_temp


# ------- batch 5 (1), ST-1: a stuck tab's bar says only what is true

def keys_of(view):
    """Every PdfPane status key on `view` and its text."""
    return {k: v for k, v in view.status.items() if k.startswith("pdf")}


def gap_reloaded(number, view, route="vouched", order="314"):
    """A plugin reload inside a plain save's gap (its post withheld past
    the reload): the tab is stuck. Its stuck line."""
    menu_save(view, withhold_post=True)
    reloaded(number, route, order)
    return err(view)


def the_late_post(view):
    """The withheld post of the dead generation's save, late: no record of
    the new generation's takes it."""
    hook(view, "on_post_save")
    run_for(500)


def stuck_save(view):
    """A save of the stuck tab, refused (_stuck_save at its pre, then
    _put_back_stuck at its post): say_stuck runs at both."""
    console(lambda: (menu_save(view), run_for(2500)))


def unstick(view):
    """The row's end. A stuck tab rests at REFUSAL or its dead save's decoy,
    and that generation's decoy and holds stay until Sublime exits (X-Y2',
    X-Z; not ST-1's): the process ends here -- the record, the views, the
    holds and the decoys go."""
    V.SAVES.clear()
    for other in WIN.views_:
        other.valid = False
    for handle in ours():
        WINAPI.CloseHandle(handle)
    for name in os.listdir(TEMP):
        if name.startswith("pdfpane-save-"):
            os.remove(os.path.join(TEMP, name))


def st1_lines(view, viewer):
    """ST1's shape: the page line, a past act's line, a find answer -- each
    by its own writer (the act's line with the text highlight_at writes)."""
    viewer.update_status()
    viewer._set_sync_status("PdfPane: highlighted maps -- ctrl+s to keep "
                            "it, or \"Discard unsaved marks\"")
    viewer.set_find_status("PdfPane: 3 of 12 matches")


@row(266, [("(st1)", "ST1: a page line, a sync line, a find answer"),
           ("(st2)", "ST2: the save line, a Save As line with its copy"),
           ("(st3)", "the copy deleted: the next post, an activation"),
           ("(st4)", "a declined tab"),
           ("(st5)", "the write-nothing warning"),
           ("(st6)", "both routes, a clone made before"),
           ("(st7)", "7 s after the reload"),
           ("(st8)", "S-6 names a C-7 copy"),
           ("(st9)", "an F-1 copy stays named (3-a)")])
def _(arm, label):
    # Batch 5 (1), ST-1 (design.md (1), its attack and the coordinator's
    # settlements): becoming stuck ends every line but the ones about the
    # file or a kept copy, on every view of the buffer (stuck_clear, first
    # in say_stuck). Erased: pdfpane, pdfpane_sync, pdfpane_find, the disk
    # line and its setting, the save line and its reason. The Save As line
    # becomes the bare pointer "... from an earlier Save As is still kept
    # in <copy>" while that copy is there, else goes -- and goes when S-6
    # names a C-7 copy; the write-nothing warning stays while the PDF is
    # not complete. The keep tests run again at every say_stuck and when
    # he activates the stuck tab. Reverts: each erase removed ((st1));
    # clear_save_status skipped, the Save As line erased always or kept
    # whole ((st2)); the keep tests read once, no activation test ((st3));
    # the disk setting left ((st4)); the warning kept or erased always
    # ((st5)); the tab alone, not every view ((st1), (st6)); the pointer
    # beside a C-7 copy ((st8)); (st7) and (st9) pin.
    tag = "row 266 %s %s" % (arm, label)
    name = "thesis.pdf"
    stuck_head = "PdfPane: %s was being saved when PdfPane reloaded" % name

    def only_stuck(views, extra=None):
        want = dict(extra or {})
        return all(set(keys_of(v)) == {"pdfpane_err"} | set(want)
                   and keys_of(v)["pdfpane_err"].startswith(
                       ("PdfPane: a Save As of", stuck_head))
                   and all(keys_of(v).get(k) == t for k, t in want.items())
                   for v in views)

    if arm in ("(st1)", "(st6)", "(st7)"):
        routes = BOTH if arm == "(st6)" else [("vouched", "314")]
        for route, order in routes:
            reset()
            path = copy_of(name)
            view, viewer = open_tab(path)
            other = clone(view)
            mark(viewer)
            st1_lines(view, viewer)
            before = keys_of(view)
            said = gap_reloaded(266, view, route, order)
            if arm == "(st7)":
                run_for(7000)           # the dead generation's 6 s expiry
            views = (view, other)
            check("%s (%s, %s): on the tab and its clone only S-6's line"
                  % (tag, route, order),
                  V.stuck(view) and said.startswith(stuck_head)
                  and {"pdfpane", "pdfpane_sync", "pdfpane_find"}
                  <= set(before) and only_stuck(views),
                  "before=%r after=%r clone=%r" % (
                      sorted(before), keys_of(view), keys_of(other)))
            the_late_post(view)
            unstick(view)
        return
    if arm in ("(st2)", "(st3)", "(st8)"):
        path = copy_of(name)
        view, viewer = open_tab(path)
        mark(viewer)
        # A Save As whose copy did not go over: its copy kept and pointed
        # to (C-6).
        target = os.path.join(folder(), "target.pdf")
        with open(target, "wb") as fh:
            fh.write(b"his old file\n")
        undo = copy_over_fails("at the open")
        try:
            save_as(view, target)
        finally:
            undo()
        copy = V.kept_copy(view)
        pointer = ("PdfPane: your annotated PDF from an earlier Save As is "
                   "still kept in %s" % copy)
        saveas = view.get_status("pdfpane_saveas")
        if arm == "(st8)":
            # A second Save As, interrupted by the reload: S-6 names its
            # copy (C-7), the newest.
            second = os.path.join(folder(), "second.pdf")
            save_as(view, second,
                    act=lambda v: menu_save(v, withhold_post=True))
            reloaded(266, "vouched", "314")
            said = err(view)
            check("%s: S-6 names the interrupted Save As's copy; the older "
                  "Save As line goes" % tag,
                  copy and saveas and said.startswith("PdfPane: a Save As of")
                  and copy not in said and only_stuck([view]),
                  "said=%r keys=%r" % (said, keys_of(view)))
            the_late_post(view)
            unstick(view)
            return
        # ST2: the save line "found it read-only" with its reason, then a
        # refusal's gap and the reload.
        read_only(path)
        try:
            console(lambda: (menu_save(view), run_for(2500)))
            reason = view.settings().get("pdf_pane_save_reason")
            saved = line(view)
            said = gap_reloaded(266, view)
        finally:
            writable(path)
        if arm == "(st2)":
            check("%s: the save line and its reason gone, the Save As line "
                  "the bare pointer, S-6's marks form" % tag,
                  "found it read-only" in saved and reason and copy
                  and saveas and saveas != pointer
                  and "restart Sublime to save its 1 mark(s)" in said
                  and not view.settings().get("pdf_pane_save_reason")
                  and only_stuck([view], {"pdfpane_saveas": pointer}),
                  "saved=%r keys=%r" % (saved, keys_of(view)))
            the_late_post(view)
            unstick(view)
            return
        os.remove(copy)
        activate(view)
        check("%s: the copy deleted, he activates the stuck tab: the "
              "pointer goes" % tag,
              copy and only_stuck([view]), "keys=%r" % keys_of(view))
        # Again, through the next refused save: a Save As line put back by
        # hand is read again there (the keep test at every say_stuck).
        view.set_status("pdfpane_saveas", pointer)
        stuck_save(view)
        check("%s: the copy deleted, the next refused save's post: the "
              "pointer goes" % tag, only_stuck([view]),
              "keys=%r" % keys_of(view))
        unstick(view)
        return
    if arm == "(st4)":
        path, view, viewer = declined_tab(name)
        before = (view.get_status("pdfpane_disk"),
                  view.settings().get("pdf_pane_disk_changed"))
        said = gap_reloaded(266, view)
        check("%s: the disk line and its setting gone" % tag,
              all(before) and V.stuck(view)
              and not view.settings().get("pdf_pane_disk_changed")
              and only_stuck([view]),
              "before=%r keys=%r setting=%r" % (
                  before, keys_of(view),
                  view.settings().get("pdf_pane_disk_changed")))
        the_late_post(view)
        unstick(view)
        return
    if arm == "(st5)":
        warning = ("PdfPane: %s was overwritten with this tab's page text "
                   "-- probably another plugin's save" % name)
        for case in ("still page text", "complete again", "activation"):
            reset()
            path = copy_of(name)
            original = read(path)
            view, viewer = open_tab(path)
            mark(viewer)
            gap_reloaded(266, view)
            # The warning by its own writer, the file page text: what the
            # stuck tab's next say_stuck (a refused save) reads.
            with open(path, "wb") as fh:
                fh.write(b"\n" * 69)
            V.say_overwritten(view, warning)
            if case == "complete again":
                with open(path, "wb") as fh:
                    fh.write(original)
            the_late_post(view)
            stuck_save(view)
            if case == "activation":
                kept_then = overwritten(view) == warning
                with open(path, "wb") as fh:
                    fh.write(original)
                activate(view)
                ok = kept_then and only_stuck([view])
            elif case == "still page text":
                ok = only_stuck([view], {"pdf_overwritten": warning})
            else:
                ok = only_stuck([view])
            check("%s: %s: the warning %s" % (
                tag, case, "kept" if case == "still page text" else "gone"),
                ok, "keys=%r" % keys_of(view))
            with open(path, "wb") as fh:
                fh.write(original)
            unstick(view)
        return
    # (st9) 3-a: an F-1 save line ("copy kept") names the copy; ST-1 erases
    # the save line, and the Save As pointer still names that copy.
    path = copy_of(name)
    view, viewer = open_tab(path)
    mark(viewer)
    alias = os.path.join(folder(), "alias.pdf")
    os.link(path, alias)
    AFTER_WRITE.append(lambda at: at == alias and another_program(
        alias, writes=True))
    try:
        save_as(view, alias)
    finally:
        release_others()
        del AFTER_WRITE[:]
    run_for(500)
    copy = V.kept_copy(view)
    saved = line(view)
    said = gap_reloaded(266, view)
    pointer = ("PdfPane: your annotated PDF from an earlier Save As is still "
               "kept in %s" % copy)
    check("%s: the F-1 save line named the copy; after ST-1 the Save As "
          "pointer still names it" % tag,
          copy and copy in saved and V.stuck(view)
          and view.get_status("pdfpane_saveas") == pointer
          and not line(view),
          "saved=%r keys=%r" % (saved, keys_of(view)))
    the_late_post(view)
    # A "changed on disk" box from this shape (the PDF holds page lines
    # under a tab that saves again), there with ST-1 reverted too
    # (measured): not ST-1's. Its retarget checks run first.
    unstick(view)
    run_for(2500)
    del CHANGED[:]


# ------------------------------------------- R2-1: a save that runs out of time

def _spin(ms):
    """JS that holds the run `ms` ms of counted time (R._FORWARD_TIME_JS: a
    J10 step back of the clock does not stretch it), in its own function so
    it can stand in any block of the script."""
    return ("(function () {%s var spun = stopwatch(); "
            "while (spun() < %d) {} })();" % (R._FORWARD_TIME_JS, ms))


@contextlib.contextmanager
def slow_save(timeout=1.5, grace=2.0, after_run=None, **spins):
    """R2-1's rows: the flush script with a spin at each named point (ms;
    or the JS given as a string),
    FLUSH_TIMEOUT and FLUSH_GRACE lowered; `after_run(path)` runs once the
    flush's mutool run has returned -- killed -- and before the save
    judges what it left. Yields the run times (s)."""
    script = R._FLUSH_JS
    for point, ms in spins.items():
        mark_ = "/*SPIN %s*/" % point
        if script.count(mark_) != 1:
            raise RuntimeError("slow_save: %s is not once in the script"
                               % mark_)
        script = script.replace(mark_, ms if isinstance(ms, str)
                                else _spin(ms))
    saved = (R._FLUSH_JS, R.savenet.FLUSH_TIMEOUT, R.savenet.FLUSH_GRACE,
             R.run)
    times = []
    real_run = R.run

    def run(argv, timeout=120, until_eof=False, grace=None):
        start = time.monotonic()
        value = real_run(argv, timeout, until_eof, grace)
        if until_eof:
            times.append(time.monotonic() - start)
            RUNS.append((argv, value))
            if after_run is not None:
                after_run(argv[-2])     # mutool run <js> <pdf> <password>
        return value
    R._FLUSH_JS = script
    R.savenet.FLUSH_TIMEOUT, R.savenet.FLUSH_GRACE = timeout, grace
    R.run = run
    try:
        yield times
    finally:
        (R._FLUSH_JS, R.savenet.FLUSH_TIMEOUT, R.savenet.FLUSH_GRACE,
         R.run) = saved


RUNS = []          # the flush runs of a slow_save: (argv, (rc, out, err))


def note_mark(viewer, text, page=0, y=100.0):
    viewer.add_pending(R.PageAnnotation(
        page, "Text", [(100.0, y, 118.0, y + 18.0)], text, (1.0, 1.0, 0.0)))


def texts(path):
    return sorted(a.contents for a in REAL.annotations(path)
                  if a.kind == "Text")


# Another program's incremental save of the file: a Square, through mutool.
OTHER_APPEND_JS = """
var doc = Document.openDocument(scriptArgs[0]);
var page = doc.loadPage(0);
var a = page.createAnnotation("Square");
a.setRect([10, 10, 50, 50]);
a.update();
doc.save(scriptArgs[0], "incremental");
"""


def another_append(path):
    """Another program's incremental revision of `path`, appended now."""
    js = os.path.join(folder(), "other.js")
    with open(js, "w") as fh:
        fh.write(OTHER_APPEND_JS)
    import subprocess
    subprocess.run(REAL.argv("mutool", "run", js, path), capture_output=True,
                   timeout=60, check=True)


def cut_append(path):
    """Half of a real incremental append of `path`'s own, put on it: an
    append cut short (no final %%EOF)."""
    scratch = os.path.join(folder(), "whole.pdf")
    shutil.copy(path, scratch)
    another_append(scratch)
    head, whole = os.path.getsize(path), read(scratch)
    tail = whole[head:]
    with open(path, "ab") as fh:
        fh.write(tail[:len(tail) // 2])


def later(seconds, fn):
    """fn after `seconds`, on a thread of its own: another program, during
    the run."""
    timer = threading.Timer(seconds, fn)
    timer.start()
    return timer


TIMED_OUT_ARMS = [
    ("t1", "the kill inside the walk"), ("t4", "the last record line cut"),
    ("t5", "SAVED in the grace, then a poll tick (t13)"),
    ("t6", "the grace runs out"), ("t7", "no SAVING, no grace"),
    ("t8", "another writer during the run"),
    ("t9", "our append, its SAVED lost"),
    ("t11", "a repaired file, no timeout"),
    ("t12w", "W1's timeout"), ("t12c", "a Save As copy's timeout"),
    ("t16", "our append cut"),
    ("t16u", "our append cut, the file unreadable after the kill"),
    ("t17", "the file deleted during the run")]


@row(265, TIMED_OUT_ARMS)
def _(arm, label):
    # R2-1 (design r21/design.md, revision 3 + [A4]): the Viewer's side of
    # a save that runs out of time -- the booking, the claim, the lines and
    # the poll after them -- on real mutool runs whose bounds are lowered
    # and a spin planted at a named point (slow_save). The renderer's side
    # is tests/test_timed_save.py. Reverts: each arm's own, in its check.
    tag = "row 265 %s %s" % (arm, label)
    only = os.environ.get("R21_ARMS")
    if only and arm not in only.split(","):
        return
    del RUNS[:]
    name = "r21 %s.pdf" % arm
    path = copy_of(name)
    if arm == "t11":
        # mutool repairs a broken startxref, and then cannot write
        # incrementally (no SAVED, no timeout).
        data = read(path)
        found = re.compile(rb"startxref\s*(\d+)").search(
            data, data.rfind(b"startxref"))
        with open(path, "wb") as fh:
            fh.write(data[:found.start(1)] + b"9" * len(found.group(1))
                     + data[found.end(1):])
    view, viewer = open_tab(path)
    before, claim = read(path), viewer.claim
    had = texts(path)              # the fixture's own notes
    if arm in ("t1", "t4"):
        # t4: 6 notes on one page, a planted filler line before SAVED
        # (3,204 dashes, which no reader parses) putting a block's end
        # inside a walk record, the kill inside the page's spin, its cut
        # inside a note's text (the bytes before it fix its place). Few
        # notes: mutool 1.23.10 died of SIGSEGV in the walk after 30 notes
        # on one page when the script's path was long (10 did not; measured
        # 2026-11-19), while the walk left its Page unheld (held since
        # 2026-11-25, row 1506).
        count = 6 if arm == "t4" else 30
        for i in range(count):
            note_mark(viewer, "note %d %s" % (i, "x" * 62 if arm == "t4"
                                              else ""),
                      page=0 if arm == "t4" else i % 70, y=100.0 + 2 * i)
        sent = [m.annot.contents for m in viewer.pending]
        timeout = 2.0
        planted = ({"saved": 'print(Array(3205).join("-"));', "walk": 3000}
                   if arm == "t4" else {"walk": 4000})
        with slow_save(timeout=timeout, **planted) as times:
            printed = console(lambda: ctrl_s(view))
        made = [a.contents for a in viewer.made]
        check("%s: the flush timed out in its walk, and the save is reported "
              "from mutool's own report: no save line, every note booked "
              "into `made` with its own text, none pending (t4: the cut line "
              "kept and every printed object taken as whole -- one booked "
              "from a cut text)" % tag,
              times and timeout <= times[0] < timeout + 3
              and line(view) == ""
              and sorted(made) == sorted(sent) and not viewer.pending
              and "wrote %d annotation(s)" % count in printed,
              "times=%r line=%r made=%d pending=%d out=%r" % (
                  times, line(view), len(made), len(viewer.pending),
                  [(v[0], v[1][-300:], v[2][:200]) for _a, v in RUNS]))
        check("%s: the claim is the file after the save: a poll tick says "
              "nothing" % tag, viewer.claim == V.file_state(path)
              and (tick(viewer) or True) and viewer.disk[0] == "claimed"
              and asks_line(view) == "", repr(viewer.disk))
        if arm == "t1":
            ctrl_s(view)
            note_mark(viewer, "one more")
            ctrl_s(view)
            check("%s: ctrl+s writes nothing twice (pads removed: \"cannot "
                  "tell\", the notes pending and written again)" % tag,
                  texts(path) == sorted(had + sent + ["one more"]),
                  "%d notes" % len(texts(path)))
        else:
            annots_ready(viewer)
            run_for(2500)               # Sublime's read-back of the save
            del STATUS[:]
            P.PdfPaneUndoMarkCommand(view).run(None)
            undo_said = list(STATUS)
            printed = console(lambda: ctrl_s(view))
            check("%s: ctrl+z removes his last note, its record read "
                  "again from the file" % tag,
                  texts(path) == sorted(had + sent[:-1])
                  and "not written" not in printed and not viewer.pending,
                  "%d notes; %r %r" % (len(texts(path)), undo_said,
                                       printed[-200:]))
        return
    note_mark(viewer, "his note")
    spins, after = {}, None
    timeout, grace = 1.5, 2.0
    if arm in ("t5",):
        spins, grace = {"saving": 3000}, 5.0
    elif arm in ("t6", "t12c", "t16", "t16u", "t17"):
        spins = {"saving": 8000}
    elif arm in ("t7", "t8"):
        spins, grace = {"ops": 8000}, 4.0
    elif arm == "t9":
        spins = {"saved": 8000}
    if arm == "t16":
        after = cut_append
    elif arm == "t16u":
        # Changed, then held where it cannot be read (Windows: another
        # program's exclusive handle right after the kill): read-denied
        # until the save has judged it (the real after_timeout), then
        # readable again for the rest of the model.
        def after(target):
            cut_append(target)
            os.chmod(target, 0)
        real_judge = V.after_timeout

        def judged(*args):
            try:
                return real_judge(*args)
            finally:
                writable(path)
        V.after_timeout = judged
    elif arm == "t17":
        after = os.unlink
    if arm == "t12w":
        # W1's every timeout is "timed out" (nothing written by
        # construction): even over a file another program changed meanwhile.
        BACKEND.during_write = another_append
        BACKEND.write_fails = R.TimedOut("TIMED OUT after 120s: mutool",
                                         nothing_written=True)
    if arm == "t12c":
        target = os.path.join(folder(), "the copy.pdf")
        with slow_save(timeout, grace, **spins):
            printed = console(lambda: save_as(view, target))
        check("%s: a Save As copy's timeout keeps master's line, \"copy "
              "failed\" (R-C outside the in-place branch: a timed-out "
              "reason)" % tag,
              line(view) == savenet.status_line("copy failed", 1,
                                                "the copy.pdf")
              and "could not write the copy the copy.pdf" in printed
              and unwritten(view) == 1, repr(line(view)))
        return
    if arm == "t8":
        timer = later(0.5, lambda: another_append(path))
    start = time.monotonic()
    try:
        with slow_save(timeout, grace, after_run=after, **spins) as times:
            printed = console(lambda: ctrl_s(view))
    finally:
        BACKEND.during_write = None
        BACKEND.write_fails = None
        if arm == "t16u":
            V.after_timeout = real_judge
            if os.path.exists(path):
                writable(path)
    took = time.monotonic() - start
    if arm == "t8":
        timer.join()
    said = line(view)
    base = os.path.basename(path)
    if arm == "t5":
        check("%s: SAVED came inside the grace: written, booked, claimed, "
              "no save line (no grace: the kill at the deadline, \"timed "
              "out\")" % tag,
              times and 3.0 < times[0] < 3.0 + 2 and said == ""
              and texts(path) == sorted(had + ["his note"])
              and not viewer.pending
              and [a.contents for a in viewer.made] == ["his note"]
              and viewer.claim == V.file_state(path),
              "times=%r line=%r" % (times, said))
        tick(viewer)
        check("row 265 t13 after t5: one poll tick -- no \"changed on disk\", "
              "no declined ask (the claim after the line: the declined "
              "state)", viewer.disk[0] == "claimed" and asks_line(view) == ""
              and not view.settings().get("pdf_pane_disk_changed"),
              repr((viewer.disk, asks_line(view))))
        return
    if arm == "t9":
        hint = 'the context menu\'s "%s"' % savenet.discard_caption(1)
        check("%s: the append written, its SAVED never came: \"cannot tell\", "
              "the Discard hint on the bar, nothing booked or claimed (the "
              "hint left off the bar)" % tag,
              said == savenet.status_line("cannot tell", 1, base)
              and hint in said and "Reload shows what %s holds" % base in said
              and texts(path) == sorted(had + ["his note"])
              and unwritten(view) == 1 and not viewer.made and viewer.claim == claim
              and said in printed and "could not write" not in printed,
              "line=%r texts=%r" % (said, texts(path)))
        reload_tab(view)
        wait_for(lambda: loaded(view) and V.for_view(view).annots_state
                 == "ready", 20)
        viewer = V.for_view(view)
        check("%s: then Reload -- the note in the file AND pending" % tag,
              texts(path) == sorted(had + ["his note"])
              and len(viewer.pending) == 1
              and [a.contents for page in viewer.annots_by_page.values()
                   for a in page].count("his note") == 1,
              "pending=%d" % len(viewer.pending))
        P.PdfPaneDropPendingCommand(view).run(None)
        ctrl_s(view)
        check("%s: the context menu's \"Discard 1 unsaved change\" leaves "
              "the file's one" % tag,
              not viewer.pending and texts(path) == sorted(had + ["his note"])
              and line(view) == "", "texts=%r" % texts(path))
        return
    words = {"t6": "timed out", "t7": "timed out", "t12w": "timed out",
             "t8": "cannot tell", "t16": "may be damaged",
             "t16u": "cannot tell", "t17": "gone"}
    if arm == "t11":
        # mutool's refusal of a file it had to repair (EOF 3.1): its own
        # short line, never "timed out".
        check("%s: no SAVED, no timeout: mutool's refusal, never \"timed "
              "out\" (TimedOut for any run with no SAVED)" % tag,
              said == savenet.status_line("repaired", 1, base)
              and "mutool refused to write it" in said
              and "timed out" not in said and unwritten(view) == 1,
              repr(said))
        return
    real_timeout = R.savenet.FLUSH_TIMEOUT
    R.savenet.FLUSH_TIMEOUT = timeout            # the line was said at it
    try:
        expected = savenet.status_line(words[arm], 1, base)
    finally:
        R.savenet.FLUSH_TIMEOUT = real_timeout
    nothing = (unwritten(view) == 1 and not viewer.made
               and viewer.claim == claim)
    check("%s: %r, nothing booked, nothing claimed, the marks pending"
          % (tag, words[arm]), said == expected and nothing,
          "line=%r pending=%d made=%d claim kept=%s" % (
              said, unwritten(view), len(viewer.made),
              viewer.claim == claim))
    check("%s: the console says the save line, never \"could not write the "
          "annotations\" (that line back)" % tag,
          expected in printed and "could not write" not in printed,
          repr(printed[-300:]))
    if arm == "t6":
        check("%s: killed at the grace's end, the file as it was (no kill "
              "at its end)" % tag, times and 3.5 <= times[0] < 3.5 + 1
              and read(path) == before, "times=%r" % times)
    if arm == "t7":
        check("%s: killed AT the deadline: no SAVING, no grace (the grace "
              "without SAVING)" % tag, times and times[0] < 1.5 + 1
              and read(path) == before, "times=%r" % times)
    if arm == "t8":
        tick(viewer)
        check("%s: then the poll's declined line, for a dirty tab whose file "
              "is off the claim (the claim taken: none)" % tag,
              viewer.disk[0] == "changed"
              and asks_line(view) == P.declined.disk_line(path),
              repr((viewer.disk, asks_line(view))))
    if arm == "t17":
        tick(viewer)
        check("%s: the GONE line stands, the save line says no \"Reload "
              "shows\" (\"cannot tell\"'s words for a gone file)" % tag,
              viewer.disk[0] == "gone"
              and asks_line(view) == P.declined.gone_line(path)
              and "Reload" not in said, repr((viewer.disk, asks_line(view))))


# ------------------- the loading line's count (his decision 2026-11-19, A)

def big_copy(name):
    """A copy of a generated 20,000-page PDF (tests/bigpdf.py): a read
    long enough to count."""
    sys.path.insert(0, os.path.join(REPO, "tests"))
    from bigpdf import big_pdf
    return big_pdf(os.path.join(folder(), name))


def pdfpane_said(view):
    """Every `pdfpane` value `view` is given from now on."""
    said = []
    real = view.set_status

    def set_status(key, value):
        if key == "pdfpane":
            said.append(value)
        return real(key, value)
    view.set_status = set_status
    return said


def counts(said):
    return [line for line in said if " pages read" in line]


@row(267, [("l3", "a count posted before the landing, run after it"),
           ("l4", "a new load while the old load's counts are queued"),
           ("l6a", "a clone with no place"),
           ("l6b", "a heir's clone (rig F's shape)"),
           ("l8", "a failed load"),
           ("l10", "a fresh open (his decision 2026-11-19)"),
           ("l11", "a Viewer's own rebuild (his decision 2026-11-19)"),
           ("l12", "a rebuild that fails, a count said")])
def _(arm, label):
    # The loading line (design ~/.claude-scratch/pdfpane/loading/design.md):
    # "PdfPane: loading x.pdf -- 3,200 of 10,368 pages read", posted by the
    # read's LoadProgress, said only while it is news -- the live
    # generation's Viewer, open, not landed -- on every view of the buffer.
    # The renderer's side is tests/test_loading.py. Reverts: each arm's own,
    # in its check.
    tag = "row 267 %s %s" % (arm, label)
    if arm == "l3":
        path = copy_of("l3.pdf")
        view, viewer = open_tab(path)
        page_line = view.get_status("pdfpane")
        # A post LoadProgress queued before _loaded, run only now.
        viewer._say_count(viewer.generation, 30, 70)
        check("%s: the page line stays (no `layout is None` guard: the "
              "count over it)" % tag,
              page_line and " pages read" not in page_line
              and view.get_status("pdfpane") == page_line,
              repr((page_line, view.get_status("pdfpane"))))
        return
    if arm == "l4":
        # A kept tab's Reload starts Viewer A, held at its read; A goes
        # (closed: the tab's next load supersedes it) and a second Reload
        # starts Viewer B. A count A posted, run now, says nothing; B's
        # does.
        path = copy_of("l4.pdf")
        view, viewer = open_tab(path)
        heir = clone(view)
        BACKEND.geometry_fails = True
        close(view, "nein")
        wait_for(lambda: not heir.valid or err(heir))
        BACKEND.geometry_fails = False
        if not is_kept(heir):
            raise RuntimeError("no kept heir for %s" % path)
        BACKEND.gate.clear()
        try:
            reload_tab(heir)
            old = V.for_view(heir)
            stale = old.generation
            old.close()
            reload_tab(heir)
            new = V.for_view(heir)
            loading = heir.get_status("pdfpane")
            old._say_count(stale, 12, 70)
            after_old = heir.get_status("pdfpane")
            new._say_count(new.generation, 20, 70)
            after_new = heir.get_status("pdfpane")
        finally:
            BACKEND.gate.set()
        wait_for(lambda: new.layout is not None)
        check("%s: only the new load's counts -- A's says nothing, B's is "
              "said (no generation and no closed guard: A's is said too; "
              "the closed guard alone also holds it)" % tag,
              new is not old and after_old == loading
              and after_new == V.LOADING_COUNT % ("l4.pdf", "20", "70"),
              repr((loading, after_old, after_new)))
        return
    if arm == "l8":
        # A kept tab's Reload whose load fails again (as a mid-compile
        # geometry() does; truncated.pdf is repaired, so it lands).
        path = copy_of("l8.pdf")
        view, viewer = open_tab(path)
        heir = clone(view)
        BACKEND.geometry_fails = True
        close(view, "nein")
        wait_for(lambda: not heir.valid or err(heir))
        BACKEND.geometry_fails = False
        if not is_kept(heir):
            raise RuntimeError("no kept heir for %s" % path)
        other = clone(heir)
        said = pdfpane_said(other)
        BACKEND.gate.clear()
        try:
            reload_tab(heir)
            loading = V.for_view(heir)
            loading._say_count(loading.generation, 3, 70)   # a count came
            BACKEND.geometry_fails = True
        finally:
            BACKEND.gate.set()
        try:
            wait_for(lambda: V.for_view(heir) is None and err(heir), 20)
            run_for(500)
        finally:
            BACKEND.geometry_fails = False
        check("%s: the count said, then no count left on any view -- the "
              "kept line instead (B1)" % tag,
              counts(said) and " pages read" not in heir.get_status(
                  "pdfpane") and " pages read" not in other.get_status(
                  "pdfpane") and "l8.pdf" in err(heir),
              repr((heir.get_status("pdfpane"), other.get_status("pdfpane"),
                    err(heir), said)))
        return
    if arm == "l12":
        path = copy_of("l12.pdf")
        view, viewer = open_tab(path)
        run_for(1500)
        page_line = view.get_status("pdfpane")
        BACKEND.gate.clear()
        # The rebuild start: a rebuild's counts are said once its line is
        # shown -- at once with REBUILD_LINE_S 0 (row 270 holds the rule).
        real_threshold, V.REBUILD_LINE_S = V.REBUILD_LINE_S, 0
        try:
            viewer.reload()
            sublime.drain()
            viewer._say_count(viewer.doc_gen, 5, 70, rebuild=True)
            counted = view.get_status("pdfpane")
            BACKEND.geometry_fails = True
        finally:
            BACKEND.gate.set()
            V.REBUILD_LINE_S = real_threshold
        try:
            wait_for(lambda: viewer._reload_hold == "failed", 20)
            run_for(500)
        finally:
            BACKEND.geometry_fails = False
        check("%s: the count said over the page line, then the page line "
              "back after the failure (its memory reset: the count stays)"
              % tag,
              " pages read" in counted and view.get_status(
                  "pdfpane") == page_line,
              repr((page_line, counted, view.get_status("pdfpane"))))
        return
    big = big_copy("l6 the 20,000 pages.pdf")
    if arm == "l10":
        BACKEND.gate.clear()
        view, viewer = open_tab(big, loaded=False)
        said = pdfpane_said(view)
        BACKEND.gate.set()
        wait_for(lambda: viewer.layout is not None, 60)
        run_for(1500)
        check("%s: start() covers it: the counts, then the page line" % tag,
              counts(said) and (view.get_status("pdfpane") or "")
              .startswith("Page"), repr(said[:3]))
        return
    if arm == "l11":
        view, viewer = open_tab(big)
        other = clone(view)
        run_for(1500)
        tab_said, clone_said = pdfpane_said(view), pdfpane_said(other)
        # The rebuild start: its counts are said once its line is shown --
        # at once with REBUILD_LINE_S 0 (row 270 holds the rule).
        real_threshold, V.REBUILD_LINE_S = V.REBUILD_LINE_S, 0
        BACKEND.gate.clear()
        try:
            viewer.reload()
            sublime.drain()
        finally:
            BACKEND.gate.set()
            V.REBUILD_LINE_S = real_threshold
        wait_for(lambda: viewer._reload_hold is None, 60)
        run_for(1500)
        landed = view.get_status("pdfpane")
        viewer._say_count(viewer.doc_gen, 7, 20000, rebuild=True)  # late
        check("%s: the counts on the tab and its clone during the rebuild, "
              "then the rebuild's page line on both; a late count says "
              "nothing (no progress for a rebuild: no count; no fresh page "
              "line: the count stays; no landing guard: the late one is "
              "said)" % tag,
              counts(tab_said) and counts(clone_said)
              and landed.startswith("Page")
              and view.get_status("pdfpane") == landed
              and (other.get_status("pdfpane") or "").startswith("Page"),
              repr((tab_said[:2], clone_said[:2], landed,
                    view.get_status("pdfpane"), other.get_status("pdfpane"))))
        return
    if arm == "l6a":
        BACKEND.gate.clear()
        view, viewer = open_tab(big, loaded=False)
        other = clone(view)
        # The clone is made after start() said "loading x.pdf...": its
        # first line is the first count.
        tab_said, clone_said = pdfpane_said(view), pdfpane_said(other)
        BACKEND.gate.set()
        wait_for(lambda: viewer.layout is not None, 60)
        run_for(1500)
        heir = None
    else:
        path, heir, others = big, None, None
        view, viewer = open_tab(big)
        mark(viewer)
        heir = clone(view)
        other = clone(view)
        BACKEND.geometry_fails = True
        close(view, "nein")
        wait_for(lambda: not heir.valid or err(heir))
        BACKEND.geometry_fails = False
        if not is_kept(heir):
            raise RuntimeError("no kept heir for %s" % big)
        tab_said, clone_said = pdfpane_said(heir), pdfpane_said(other)
        reload_tab(heir)
        viewer = V.for_view(heir)
        wait_for(lambda: viewer is not None and viewer.layout is not None,
                 60)
        run_for(1500)
    name = os.path.basename(big)
    first = "PdfPane: loading %s..." % name
    rising = [int(line.split(" -- ")[1].split(" of ")[0].replace(",", ""))
              for line in counts(clone_said)]
    check("%s: the clone shows the loading line and its counts (%d), rising, "
          "of 20,000 (live_places: none on the clone)" % (tag, len(rising)),
          (first in clone_said or arm == "l6a") and rising
          and rising == sorted(rising)
          and all(" of 20,000 pages read" in line
                  for line in counts(clone_said)),
          repr(clone_said[:4]))
    check("%s: the tab too, and both end on the page line" % tag,
          counts(tab_said) and " pages read" not in (
              (heir or view).get_status("pdfpane") or "")
          and " pages read" not in (other.get_status("pdfpane") or "")
          and (other.get_status("pdfpane") or "").startswith("Page"),
          repr(((heir or view).get_status("pdfpane"),
                other.get_status("pdfpane"))))


# --------------- the loading line, round 2 (P-1 the final line, P-3 owner)

@contextlib.contextmanager
def line_at(method):
    """The tab's `pdfpane` line as Viewer.<method> (_loaded, _reloaded)
    begins, each time, into the list yielded."""
    seen = []
    real = getattr(V.Viewer, method)

    def spy(self, *args, **kwargs):
        seen.append(self.view.get_status("pdfpane"))
        return real(self, *args, **kwargs)
    setattr(V.Viewer, method, spy)
    try:
        yield seen
    finally:
        setattr(V.Viewer, method, real)


def done_line(name, n):
    return V.LOADING_DONE % (name, "{:,}".format(n), "{:,}".format(n))


@row(268, [("p1", "a fresh open: the final line before the layout"),
           ("p2", "a rebuild: the final line before its layout"),
           ("p3", "a recoverable damaged document"),
           ("p4", "a load that fails"),
           ("p7", "a fresh open, the writes in order"),
           ("p5", "a rebuild's counts and poll ticks between them"),
           ("p6s", "after a rebuild lands"),
           ("p6f", "after a rebuild fails"),
           ("p6d", "after a rebuild's answer is dropped (stale)"),
           ("p8", "a clone during a rebuild"),
           ("q1", "a fresh open: a frame between the final line and _loaded"),
           ("q2", "a rebuild: the same frame before _reloaded"),
           ("q3", "a load closed in the frame"),
           ("q4", "a rebuild superseded in the frame")])
def _(arm, label):
    # Round 2 of the loading line (design loading/design.md 'Round 2'):
    # P-1, when geometry() returns its boxes the read posts "N of N pages
    # read; laying them out..." before _loaded / _reloaded, past the
    # throttle, through _say_count's guards; none on an error.
    tag = "row 268 %s %s" % (arm, label)
    only = os.environ.get("R21_ARMS")
    if only and arm not in only.split(","):
        return
    if arm in ("q1", "q2", "q3", "q4"):
        # The frame for the bar to paint P-1's final line (rig 'Loading
        # round 2 (3e6f3d7)': posted back to back, painted 3/9): the landing
        # is posted LOADING_PAINT_MS after the line's write.
        path = copy_of("%s.pdf" % arm)
        frame = 0.4 if arm in ("q1", "q2") else 1.5
        real_frame = V.LOADING_PAINT_MS
        V.LOADING_PAINT_MS = int(frame * 1000)
        written, landed = [], []
        method = "_loaded" if arm in ("q1", "q3") else "_reloaded"
        real_land = getattr(V.Viewer, method)

        def land(self, *args, **kwargs):
            landed.append(time.monotonic())
            return real_land(self, *args, **kwargs)
        try:
            if arm in ("q2", "q4"):
                view, viewer = open_tab(path)
                run_for(500)
            else:
                BACKEND.gate.clear()
                view, viewer = open_tab(path, loaded=False)
            real_set = view.set_status

            def set_status(key, value):
                if key == "pdfpane" and "laying them out" in value:
                    written.append(time.monotonic())
                return real_set(key, value)
            view.set_status = set_status
            setattr(V.Viewer, method, land)
            if arm in ("q2", "q4"):
                # The rebuild start: a 70-page rebuild says its final line
                # only once its line is shown -- at once with REBUILD_LINE_S
                # 0, its timer run before the read (row 270 holds the rule).
                real_threshold, V.REBUILD_LINE_S = V.REBUILD_LINE_S, 0
                BACKEND.gate.clear()
                try:
                    viewer.reload()
                    sublime.drain()
                finally:
                    BACKEND.gate.set()
                    V.REBUILD_LINE_S = real_threshold
            else:
                BACKEND.gate.set()
            wait_for(lambda: written, 20)
            if arm == "q3":
                # Superseded in the frame as a Reload supersedes a Viewer:
                # the old one closed, a new one loading on the same tab.
                viewer.close()
                setattr(V.Viewer, method, real_land)
                V.LOADING_PAINT_MS = real_frame
                reload_tab(view)
                setattr(V.Viewer, method, land)
            elif arm == "q4":
                claim_gen = viewer.claim_gen
                viewer._drop_text()         # superseded in the frame
            wait_for(lambda: landed, 20)
            run_for(500)
        finally:
            setattr(V.Viewer, method, real_land)
            V.LOADING_PAINT_MS = real_frame
        gap = landed[0] - written[0] if written and landed else None
        if arm in ("q1", "q2"):
            check("%s: the landing comes at least LOADING_PAINT_MS (%d ms) "
                  "after the final line's write, then the page line (no "
                  "frame: back to back%s)"
                  % (tag, frame * 1000, "" if arm == "q1"
                     else "; the frame on start() only"),
                  gap is not None and gap >= frame - 0.02
                  and view.get_status("pdfpane").startswith("Page"),
                  repr((gap, view.get_status("pdfpane"))))
        elif arm == "q3":
            new = V.for_view(view)
            # Both landings: the new Viewer's, and the old one's after its
            # longer frame.
            wait_for(lambda: len(landed) >= 2, 20)
            run_for(500)
            check("%s: the closed load lands nothing and leaves nothing -- "
                  "the new Viewer's page line on the tab (no generation "
                  "guard: the old one lands)" % tag,
                  gap is not None and viewer.layout is None
                  and new is not viewer and new.layout is not None
                  and view.get_status("pdfpane").startswith("Page"),
                  repr((gap, viewer.layout is None,
                        view.get_status("pdfpane"))))
        else:
            check("%s: the superseded rebuild's answer is dropped -- it "
                  "claims nothing (no doc_gen guard: it lands and claims); "
                  "the line ends on a page line" % tag,
                  gap is not None and viewer.claim_gen == claim_gen
                  and viewer.disk[0] != "reloading"
                  and view.get_status("pdfpane").startswith("Page"),
                  repr((gap, viewer.claim_gen, claim_gen, viewer.disk,
                        view.get_status("pdfpane"))))
        return
    if arm in ("p5", "p6s", "p6f", "p6d", "p8"):
        # P-3: the count owns `pdfpane` until the reload ends. A rebuild of
        # a tab and a clone, its read held at the probe's gate, counts said
        # on the model's clock with poll ticks between them.
        path = copy_of("%s.pdf" % arm)
        view, viewer = open_tab(path)
        other = clone(view)
        run_for(1500)
        page_line = view.get_status("pdfpane")
        tab_said, clone_said = pdfpane_said(view), pdfpane_said(other)
        BACKEND.gate.clear()
        # The rebuild start: the counts are said once the rebuild's line is
        # shown -- at once with REBUILD_LINE_S 0 (row 270 holds the rule).
        real_threshold, V.REBUILD_LINE_S = V.REBUILD_LINE_S, 0
        try:
            viewer.reload()
            sublime.drain()
            V.REBUILD_LINE_S = real_threshold
            for done, page in ((10, 5), (30, 12), (50, 20)):
                viewer._say_count(viewer.doc_gen, done, 70, rebuild=True)
                # p5, p8: he scrolls through the rebuild's read -- a page
                # turn on both views; then two poll ticks. p6: no scroll,
                # so only the reset memory brings the page line back.
                for scrolled in ((view, other) if arm in ("p5", "p8")
                                 else ()):
                    scrolled.set_viewport_position(
                        (0, viewer.layout.page_top(page) + 5), False)
                tick(viewer)
                tick(viewer)
            during = (view.get_status("pdfpane"), other.get_status("pdfpane"))
            if arm == "p6f":
                BACKEND.geometry_fails = True
            elif arm == "p6d":
                viewer._drop_text()         # the answer will be stale
        finally:
            BACKEND.gate.set()
            V.REBUILD_LINE_S = real_threshold
        try:
            wait_for(lambda: viewer._count_owner is None if arm == "p6d"
                     else viewer._reload_hold != ("reading", viewer.doc_gen),
                     20)
            run_for(1000)
            tick(viewer)
        finally:
            BACKEND.geometry_fails = False
        after = (view.get_status("pdfpane"), other.get_status("pdfpane"))
        count = V.LOADING_COUNT % (os.path.basename(path), "50", "70")
        if arm in ("p5", "p8"):
            said = tab_said if arm == "p5" else clone_said
            pages = [line for line in said if line.startswith("Page")]
            check("%s: the %s's writes are counts until the landing, then "
                  "its page line, no page line between (%s)"
                  % (tag, "tab" if arm == "p5" else "clone",
                     "the skip removed: the flip" if arm == "p5"
                     else "the skip on the tab's place only"),
                  during == (count, count) and pages
                  and said.index(pages[0]) >= len(said) - len(pages)
                  and all(line.startswith("Page")
                          for line in said[said.index(pages[0]):])
                  and after[0].startswith("Page")
                  and after[1].startswith("Page"),
                  repr((during, said[-4:], after)))
            return
        check("%s: the page line written again on both views (the memory "
              "not reset at _reloaded: the count stands for good)" % tag,
              during == (count, count) and after[0].startswith("Page")
              and after[1].startswith("Page") and not viewer.count_owns_line(),
              repr((during, after, page_line, viewer._count_owner,
                    viewer.disk[0], viewer._reload_hold, viewer.doc_gen)))
        return
    big = big_copy("p the 20,000 pages.pdf")
    name = os.path.basename(big)
    if arm in ("p1", "p7"):
        BACKEND.gate.clear()
        view, viewer = open_tab(big, loaded=False)
        said = pdfpane_said(view)
        with line_at("_loaded") as seen:
            BACKEND.gate.set()
            wait_for(lambda: viewer.layout is not None, 60)
            run_for(1500)
        landed = view.get_status("pdfpane")
        if arm == "p1":
            check("%s: the line as _loaded begins is %r; then the page line "
                  "(no final post: the throttled count below 20,000 stands)"
                  % (tag, done_line(name, 20000)),
                  seen == [done_line(name, 20000)]
                  and landed.startswith("Page"), repr((seen, landed)))
        else:
            final = said.index(done_line(name, 20000)) \
                if done_line(name, 20000) in said else -1
            check("%s: counts, the final line, then the page line -- no page "
                  "line before the final one" % tag,
                  final > 0 and all(" pages read" in line
                                    for line in said[:final])
                  and said[final + 1:] and all(
                      line.startswith("Page") for line in said[final + 1:]),
                  repr(said))
        return
    if arm == "p2":
        view, viewer = open_tab(big)
        run_for(1500)
        with line_at("_reloaded") as seen:
            viewer.reload()
            wait_for(lambda: viewer._reload_hold is None, 60)
            run_for(1500)
        check("%s: the line as _reloaded begins is %r; then the page line "
              "(the final post on start() only: a count stands)"
              % (tag, done_line(name, 20000)),
              seen == [done_line(name, 20000)]
              and view.get_status("pdfpane").startswith("Page"),
              repr((seen, view.get_status("pdfpane"))))
        return
    if arm == "p3":
        real = BACKEND.geometry

        def damaged(pdf, password=None, **counted):
            boxes = real(pdf, password=password, **counted)
            raise R.DamagedDocument("p3 is damaged (the probe)", boxes,
                                    recoverable=True)
        BACKEND.geometry = damaged
        try:
            BACKEND.gate.clear()
            view, viewer = open_tab(big, loaded=False)
            with line_at("_loaded") as seen:
                BACKEND.gate.set()
                wait_for(lambda: viewer.layout is not None, 60)
                run_for(1500)
        finally:
            del BACKEND.geometry
        landed = view.get_status("pdfpane")
        check("%s: the final line too, then the page line and its warning"
              % tag, seen == [done_line(name, 20000)]
              and landed.startswith("Page") and "p3 is damaged" in landed,
              repr((seen, landed)))
        return
    # p4: a kept tab's Reload whose read counts, then fails.
    view, viewer = open_tab(big)
    heir = clone(view)
    BACKEND.geometry_fails = True
    close(view, "nein")
    wait_for(lambda: not heir.valid or err(heir))
    BACKEND.geometry_fails = False
    if not is_kept(heir):
        raise RuntimeError("no kept heir for %s" % big)
    real = BACKEND.geometry

    def fails(pdf, password=None, **counted):
        real(pdf, password=password, **counted)
        raise R.RendererError("p4 failed (the probe)")
    said = pdfpane_said(heir)
    BACKEND.geometry = fails
    try:
        reload_tab(heir)
        wait_for(lambda: V.for_view(heir) is None and "p4 failed" in (
            err(heir) + heir.get_status("pdfpane")), 60)
        run_for(1500)
    finally:
        del BACKEND.geometry
    check("%s: counts, but no final line, and the failure line (the final "
          "line posted before the error check)" % tag,
          counts(said) and not any("laying them out" in line
                                   for line in said)
          and "could not open %s" % name in err(heir),
          repr((said[-3:], err(heir), heir.get_status("pdfpane"))))


# ------------- F1: never put Sublime's bytes in a PdfPane tab (2026-11-20)

RFOC = "reload_file_on_change"


@contextlib.contextmanager
def retargets_seen():
    """Every retarget of any view, as (name, the buffer's setting then)."""
    seen = []
    real = View.retarget

    def retarget(self, name):
        seen.append((name, self.buf.watched()))
        return real(self, name)
    View.retarget = retarget
    try:
        yield seen
    finally:
        View.retarget = real


def reverts_of(view):
    return [c for c in view.commands if c == "revert"]


def planted_true(view):
    """He (or another plugin) set the buffer's reload_file_on_change back to
    true -- the belt's case -- through the model's per-buffer key."""
    view.buf.settings[RFOC] = True


@row(269, [("f1w", "prepare_view: the setting before the birth retarget, "
                   "Windows"),
           ("f1l", "the same, not Windows"),
           ("f2c", "a clone's activation writes it again"),
           ("f2h", "a heir's attach writes it again"),
           ("f2s", "y_sweep writes it again"),
           ("f3", "the give back writes it before the retarget"),
           ("f4", "the read-backs, setting False: none"),
           ("f5", "the belt: setting True, the read-back runs"),
           ("f6", "detach and the reload keep it"),
           ("f7", "asks_first against the poll's verdict"),
           ("f9", "his File > Revert"),
           ("f10", "the model's rule and its True control"),
           ("f11", "\"cannot tell\", then an outside change")])
def _(arm, label):
    # F1 (spec ~/.claude-scratch/pdfpane/freeze/f1-spec.md, his "ok"
    # 2026-11-20): reload_file_on_change False on every PdfPane buffer,
    # written early and never erased; the read-back dormant behind it;
    # PdfPane's own ask (asks_first) in step 4; his Revert a reload. The
    # model's measured rule: the setting is the buffer's, and with it False
    # Sublime neither re-reads nor boxes. Reverts: each arm's own, in its
    # check.
    tag = "row 269 %s %s" % (arm, label)
    only = os.environ.get("R21_ARMS")
    if only and arm not in only.split(","):
        return
    path = copy_of("f1 %s.pdf" % arm)
    if arm in ("f1w", "f1l"):
        WINDOWS[0] = arm == "f1w"
        with retargets_seen() as seen:
            view, viewer = open_tab(path)
        births = [watched for name, watched in seen if name == path]
        check("%s: the buffer's setting False at the birth retarget, no "
              "read of the PDF (the write inside the Windows-only branch: "
              "True off Windows)" % tag,
              births and births[0] is False and view.buf.reads == 0
              and not reverts_of(view)
              and view.settings().get(RFOC, True) is False,
              repr((seen, view.buf.reads, reverts_of(view))))
        return
    view, viewer = open_tab(path)
    if arm in ("f2c", "f2h", "f2s"):
        # A buffer that lost it (another plugin, or he): the next
        # y_everywhere writes it again, whatever the view.
        # Each view dressed first (y_everywhere has met it), then the
        # buffer loses the setting: written again on a view already met.
        if arm == "f2c":
            other = clone(view)
            hook(other, "on_activated")
            planted_true(view)
            hook(other, "on_activated")
        elif arm == "f2h":
            other = clone(view)
            hook(other, "on_activated")
            planted_true(view)
            close(view, "nein")             # the hand-over's attach
            wait_for(lambda: V.for_view(other) is not None
                     and V.for_view(other).layout is not None, 20)
            run_for(500)
        else:
            other = view
            planted_true(view)
            V.y_sweep()
        check("%s: the buffer's setting False again (y_everywhere writing it "
              "once per view: it stays true)" % tag,
              other.settings().get(RFOC, True) is False
              and view.buf.settings.get(RFOC) is False,
              repr(view.buf.settings))
        return
    if arm == "f3":
        # A buffer made while PdfPane was off has no setting: the give back
        # writes it before the name comes back, and nothing reads the PDF.
        with retargets_seen() as seen:
            def unload():
                sublime_plugin.unload_plugin(reloads.BOOT)
                view.buf.settings.pop(RFOC, None)       # made while off
                sublime_plugin.load_plugin(reloads.BOOT)
            reloads._in_order("314", unload)
            run_for(2500)
        back = [watched for name, watched in seen if name == path]
        check("%s: at the give back's retarget the setting is already False; "
              "no read of the PDF (written after the retarget, or not at "
              "all: True there)" % tag,
              back and back[0] is False
              and view.settings().get(RFOC, True) is False
              and view.buf.reads == 0, repr((seen, view.buf.reads)))
        return
    if arm in ("f4", "f5"):
        # The read-back's callers: the birth (open_tab above), a plain save
        # (_undivert), a Save As that lands (_finish_save_as) and one whose
        # copy did not go over (_copy_not_over).
        if arm == "f5":
            planted_true(view)
        mark(viewer)
        ctrl_s(view)
        run_for(2500)
        plain = list(reverts_of(view))
        if arm == "f5":
            check("%s: the belt -- the buffer set back to true -- gets "
                  "today's read-back at the save (the gate on an "
                  "assumption: none)" % tag,
                  plain and not V._reading
                  and view.buf.text.count("\n") == viewer.n_pages() - 1,
                  repr((view.commands[-6:], V._reading)))
            return
        mark(viewer)
        target = os.path.join(folder(), "landed.pdf")
        save_as(view, target)
        landed = list(reverts_of(view))
        view2, viewer2 = open_tab(copy_of("f4 b.pdf"))
        mark(viewer2)
        undo = copy_over_fails("at the open")
        try:
            save_as(view2, os.path.join(folder(), "not over.pdf"))
        finally:
            undo()
        check("%s: the birth, a plain save, a Save As landing and one whose "
              "copy did not go over issue no Revert, nothing is read back, "
              "the save completes and K0 runs at once (the gate in one "
              "caller instead of read_back)" % tag,
              not plain and not landed and not reverts_of(view2)
              and not V._reading and view.buf.reads == 0
              and not viewer.pending and V.unwritten(view2) == 1
              and view2.buf.dirty(),
              repr((view.commands[-8:], view2.commands[-8:], V._reading,
                    view.buf.reads, V.unwritten(view2), view2.buf.dirty())))
        return
    if arm == "f6":
        # The detach (the reload's unload) and the give back: the setting
        # is never erased, not even between them.
        mark(viewer)
        between = []

        def route():
            sublime_plugin.unload_plugin(reloads.BOOT)
            between.append(view.buf.settings.get(RFOC))
            sublime_plugin.load_plugin(reloads.BOOT)
        reloads._in_order("314", route)
        run_for(2500)
        check("%s: False after the detach and after the give back (an "
              "erase at detach: None between)" % tag,
              between == [False] and view.buf.settings.get(RFOC) is False,
              repr((between, view.buf.settings)))
        return
    if arm == "f7":
        # Step 4: the tab asks first (marks, or always_prompt) -> CHANGED;
        # else reload_on_change decides -- whatever Sublime's own setting.
        verdicts = []
        for case in ("marks", "always_prompt", "clean"):
            for reload in (True, False):
                reset()
                path = copy_of("f7 %s %s.pdf" % (case, reload))
                view, viewer = open_tab(path)
                V.settings().set("reload_on_change", reload)
                if case == "marks":
                    mark(viewer)
                elif case == "always_prompt":
                    view.settings().set("always_prompt_for_file_reload",
                                        True)
                replaced(path)
                tick(viewer)
                run_for(1500)
                wait_for(lambda: viewer.disk[0] != "reloading", 20)
                run_for(500)
                verdicts.append((case, reload, viewer.disk[0]))
                V.settings().erase("reload_on_change")
        expected = [("marks", True, "changed"), ("marks", False, "changed"),
                    ("always_prompt", True, "changed"),
                    ("always_prompt", False, "changed"),
                    ("clean", True, "claimed"), ("clean", False, "changed")]
        check("%s: marks / always_prompt -> CHANGED, a clean tab reloads "
              "only with reload_on_change (asks still reading "
              "reload_file_on_change: the marked tab reloads)" % tag,
              verdicts == expected, repr(verdicts))
        return
    if arm == "f9":
        # His File > Revert lands the bytes: a reload of his, marked or
        # clean, whenever the file is not the claim; with a read-back in
        # flight, a repair only.
        results = []
        for case in ("marked", "clean", "reading"):
            reset()
            path = copy_of("f9 %s.pdf" % case)
            view, viewer = open_tab(path)
            V.settings().set("reload_on_change", False)
            if case == "marked":
                mark(viewer)
            replaced(path)
            tick(viewer)
            run_for(500)
            before = viewer.claim
            if case == "reading":
                V._reading[view.buffer_id()] = None     # one in flight
            revert(view)
            run_for(500)
            tick(viewer)
            run_for(500)
            wait_for(lambda: viewer.claim != before
                     and viewer.disk[0] != "reloading", 5)
            run_for(500)
            results.append((case, viewer.claim != before,
                            viewer.claim == V.file_state(path)))
            V._reading.pop(view.buffer_id(), None)
            V.settings().erase("reload_on_change")
        check("%s: marked -> his reload; clean (reload_on_change off) -> his "
              "reload; a read-back in flight -> a repair only (the setting "
              "gate kept: no reload; the dirty gate kept: the clean one a "
              "repair)" % tag,
              results == [("marked", True, True), ("clean", True, True),
                          ("reading", False, False)], repr(results))
        return
    if arm == "f10":
        # The put-back of a refused save over a stale state: no C with the
        # setting False; the CONTROL, the same buffer set true, boxes.
        boxes = []
        for control in (False, True):
            reset()
            path = copy_of("f10 %s.pdf" % control)
            view, viewer = open_tab(path)
            mark(viewer)
            ctrl_s(view)                    # completed: the decoy's state
            run_for(2500)
            mark(viewer)
            if control:
                planted_true(view)
            read_only(path)
            try:
                menu_save(view)             # refused, put back
                run_for(3000)
            finally:
                writable(path)
            boxes.append(list(CHANGED))
            del CHANGED[:]                  # the control's box, counted here
        check("%s: no \"changed on disk\" with the setting False; the "
              "control (true) boxes (the model ignoring the setting: the "
              "False arm boxes)" % tag,
              boxes[0] == [] and boxes[1] != [], repr(boxes))
        return
    # f11: "cannot tell" (R2-1) on a marked tab, then an outside change:
    # CHANGED, and the poll never reloads it by itself (X-R21-AUTORELOAD
    # retired).
    V.settings().set("reload_on_change", True)
    try:
        note_mark(viewer, "his note")
        with slow_save(1.5, 2.0, saved=8000):
            console(lambda: ctrl_s(view))
        said = line(view)
        tick(viewer)
        first = viewer.disk[0]
        replaced(path)
        tick(viewer)
        run_for(1500)
    finally:
        V.settings().erase("reload_on_change")
    check("%s: \"cannot tell\", then CHANGED before and after an outside "
          "change, the mark pending, never reloaded by itself" % tag,
          "cannot tell" in said and first == "changed"
          and viewer.disk[0] == "changed" and unwritten(view) == 1,
          repr((said, first, viewer.disk[0], unwritten(view))))


# ------------------------------------------------- the once-only option

def once_only():
    """UNREAL option, shown and never counted: on_pre_save once per buffer,
    for the view the save started in. What rows 13 and 30 depend on."""
    for number in (13, 30):
        reset()
        HOOKS[0] = "once"
        PREFIX[0] = "[once-only option, not counted] "
        failed = len(FAIL)
        try:
            ROWS[number]()
        except Exception as e:
            print("row %d raised under once-only: %r" % (number, e))
        HOOKS[0] = "per-view"
        PREFIX[0] = ""
        shown = FAIL[failed:]
        del FAIL[failed:]
        print("INFO once-only option, row %d: %s" % (
            number, "holds" if not shown else "does not hold -- " +
            "; ".join(shown)))


# ---------- the rebuild start (2026-11-20; his decision: "2s is ok")

@contextlib.contextmanager
def set_in_memory(name, value):
    """viewer.<name> set for the block, as the rig sets it in memory."""
    real = getattr(V, name)
    setattr(V, name, value)
    try:
        yield
    finally:
        setattr(V, name, real)


@contextlib.contextmanager
def sleeps_seen():
    """Every time.sleep the viewer module makes, any thread's."""
    seen = []
    real = V.time

    class Recording(object):
        def __getattr__(self, name):
            return getattr(real, name)

        def sleep(self, seconds):
            seen.append(seconds)
            real.sleep(seconds)
    V.time = Recording()
    try:
        yield seen
    finally:
        V.time = real


def ticks_for(viewer, ms, step=120):
    """The model's clock `ms` on, a poll tick every `step` ms of it."""
    while ms > 0:
        run_for(min(step, ms))
        tick(viewer)
        ms -= step


def the_threshold(t0, threshold):
    """The rebuild's REBUILD_LINE_S timer, posted at `t0`."""
    due = t0 + int(threshold * 1000)
    return [t for t in sublime._delayed if t[0] == due][-1]


FRAME = 0.123           # LOADING_PAINT_MS in memory: a sleep no one else makes


@row(270, [("rs1", "a rebuild past the threshold, counted"),
           ("rs2", "the same, uncounted (Poppler)"),
           ("rs3", "a fast rebuild, 70 pages, the count kept"),
           ("rs4", "counts before the threshold, a queued older one after"),
           ("rs5", "the read ends just before the threshold's timer runs"),
           ("rs6s", "a shown line, then the landing"),
           ("rs6f", "a shown line, then a failure"),
           ("rs6d", "a shown line, then a stale answer"),
           ("rs7", "a clone with no place"),
           ("rs8", "a fresh open"),
           ("rs10", "a failure with the timer pending"),
           ("rs11", "the timer after retired, and on an invalid view"),
           ("rs12a", "2,000 pages, the count changed, a fast read"),
           ("rs12b", "12,000 pages, the count kept, a fast read"),
           ("rs12c", "2,000 pages, the count kept, a fast read"),
           ("rs13", "_say_final: a wait that times out, a say that raises"),
           ("rs14", "REBUILD_LINE_S = 0")])
def _(arm, label):
    # The rebuild start (design ~/.claude-scratch/pdfpane/loading/design.md,
    # 'Rebuild start, round 2'): a Viewer's own rebuild says LOADING_LINE
    # only REBUILD_LINE_S into its read, and from then on the line is the
    # rebuild's (P-3) until _reloaded; counts before it are dropped; the
    # final line follows the landing's predicted hold (landing_holds), with
    # its frame only after a confirmed write. The threshold's timer runs on
    # the model's clock (run_for), the read held at the probe's gate in real
    # time. Rows rs9 and rs15 are pins (test_wiring). Reverts: each arm's,
    # in its check.
    tag = "row 270 %s %s" % (arm, label)
    only = os.environ.get("R21_ARMS")
    if only and arm not in only.split(","):
        return
    if arm == "rs13":
        # The read's own thread, alone: a posted write nobody runs in time
        # (the UI held past LOADING_PAINT_WAIT), and a say that raises.
        results = {}
        with set_in_memory("LOADING_PAINT_MS", int(FRAME * 1000)), \
                set_in_memory("LOADING_PAINT_WAIT", 0.2), \
                sleeps_seen() as slept:
            worker = threading.Thread(
                target=lambda: V.Viewer._say_final(lambda: True))
            worker.start()
            worker.join(3)
            results["timeout"] = (not worker.is_alive(), FRAME in slept)
            del slept[:]
            sublime._pending[:] = []        # the write no one ran

            def raises():
                raise RuntimeError("rs13's say raises (the probe)")
            worker = threading.Thread(
                target=lambda: V.Viewer._say_final(raises))
            worker.start()
            deadline = time.time() + 3
            while time.time() < deadline and worker.is_alive():
                try:
                    sublime.drain()
                except RuntimeError:
                    pass
                time.sleep(0.01)
            worker.join(3)
            results["raise"] = (not worker.is_alive(), FRAME in slept)
        check("%s: no frame slept on either, and the read goes on to post "
              "its landing (sleeping on a timeout, or on a raise)" % tag,
              results == {"timeout": (True, False), "raise": (True, False)},
              repr(results))
        return
    path = copy_of("%s.pdf" % arm)
    name = os.path.basename(path)
    line = V.LOADING_LINE % name
    if arm == "rs8":
        # The fresh open is unchanged: its line at once, then the final line
        # and its frame, then the page line. Revert: start() routed through
        # the threshold.
        BACKEND.gate.clear()
        with set_in_memory("LOADING_PAINT_MS", int(FRAME * 1000)), \
                sleeps_seen() as slept:
            try:
                view, viewer = open_tab(path, loaded=False)
                at_once = view.get_status("pdfpane")
                said = pdfpane_said(view)
            finally:
                BACKEND.gate.set()
            wait_for(lambda: viewer.layout is not None, 20)
            run_for(1500)
        check("%s: %r at once; the final line, its frame, the page line"
              % (tag, line), at_once == line and done_line(name, 70) in said
              and FRAME in slept
              and view.get_status("pdfpane").startswith("Page"),
              repr((at_once, said[-3:], slept)))
        return
    if arm in ("rs12a", "rs12b", "rs12c"):
        box = REAL.geometry(FIXTURE)[0]
        pages = {"rs12a": (None, 2000), "rs12b": (12000, 12000),
                 "rs12c": (2000, 2000)}[arm]

        def stub(n):
            return lambda pdf, password=None, **counted: [box] * n
        if pages[0] is not None:
            BACKEND.geometry = stub(pages[0])
        try:
            view, viewer = open_tab(path)
            said = pdfpane_said(view)
            BACKEND.geometry = stub(pages[1])
            with set_in_memory("LOADING_PAINT_MS", 1500), \
                    sleeps_seen() as slept:
                final = done_line(name, pages[1])
                viewer.reload()
                shown = wait_for(lambda: final in said, 5)
                in_frame = None
                if shown:
                    # A poll tick in the frame (the read sleeps it now).
                    tick(viewer)
                    in_frame = (view.get_status("pdfpane"),
                                viewer._count_owner == viewer.doc_gen)
                wait_for(lambda: viewer._reload_hold is None, 20)
                run_for(500)
                tick(viewer)
        finally:
            if "geometry" in BACKEND.__dict__:
                del BACKEND.geometry
        if arm == "rs12c":
            check("%s: no final line, no frame (the landing holds little)"
                  % tag, not shown and 1.5 not in slept
                  and all(value.startswith("Page") for value in said),
                  repr((said, slept)))
        else:
            check("%s: the final line, the line the rebuild's in its frame "
                  "(a tick writes no page line), the frame slept, then the "
                  "page line (the final by read time alone; `take` not "
                  "setting the owner)" % tag,
                  shown and in_frame == (final, True) and 1.5 in slept
                  and view.get_status("pdfpane").startswith("Page"),
                  repr((shown, in_frame, slept, said[-3:])))
        return
    view, viewer = open_tab(path)
    other = clone(view)
    run_for(1500)
    page_line = view.get_status("pdfpane")
    said = pdfpane_said(other if arm == "rs7" else view)
    if arm in ("rs3", "rs14"):
        threshold = V.REBUILD_LINE_S if arm == "rs3" else 0
        with set_in_memory("REBUILD_LINE_S", threshold), \
                set_in_memory("LOADING_PAINT_MS", int(FRAME * 1000)), \
                sleeps_seen() as slept:
            if arm == "rs14":
                BACKEND.gate.clear()
            try:
                viewer.reload()
                sublime.drain()
                at_once = view.get_status("pdfpane")
            finally:
                BACKEND.gate.set()
            wait_for(lambda: viewer._reload_hold is None, 20)
            run_for(int(V.REBUILD_LINE_S * 1000) + 500)   # a late timer
            tick(viewer)
        if arm == "rs3":
            stale = viewer._say_count(viewer.generation + 1, 1, 70)
            check("%s: the page line only -- no line, no final, no frame; a "
                  "superseded fresh open's count says False (the final "
                  "written / the frame slept / None returned)" % tag,
                  said and all(value.startswith("Page") for value in said)
                  and FRAME not in slept and stale is False,
                  repr((said, slept, stale)))
        else:
            check("%s: the line at once, then the final line and its frame, "
                  "then the page line -- by the same code path" % tag,
                  at_once == line and done_line(name, 70) in said
                  and FRAME in slept
                  and view.get_status("pdfpane").startswith("Page"),
                  repr((at_once, said, slept)))
        return
    with set_in_memory("REBUILD_LINE_S", 1.0):
        if arm == "rs2":
            type(BACKEND).geometry_progress = False
        captured = []
        real_progress = V.R.LoadProgress

        class Captured(real_progress):
            def __init__(self, *args, **kwargs):
                real_progress.__init__(self, *args, **kwargs)
                captured.append(self)
        V.R.LoadProgress = Captured
        BACKEND.gate.clear()
        try:
            t0 = sublime._now[0]
            viewer.reload()
            gen = viewer.doc_gen
            if arm == "rs4":
                run_for(500)
                early = [viewer._say_count(gen, 10, 70, rebuild=True)]
                run_for(300)
                early.append(viewer._say_count(gen, 20, 70, rebuild=True))
                # The live count is ahead of a post still queued behind the
                # threshold's timer (a late timer: the UI held).
                captured[-1].total, captured[-1].done = 70, 50
                sublime._order[0] += 1
                sublime._delayed.append((
                    t0 + 1000, sublime._order[0],
                    lambda: viewer._say_count(gen, 40, 70, rebuild=True)))
                run_for(200)
                run_for(200)
                # The next count, the live object at it too (the read's
                # later posts are never below it).
                captured[-1].done = 60
                viewer._say_count(gen, 60, 70, rebuild=True)
            elif arm == "rs5":
                # geometry() returns at 0.99 s; the threshold's timer runs
                # after the read ended, before _reloaded.
                reached = threading.Event()
                real_final = V.Viewer.__dict__["_say_final"]

                def spy(say):
                    reached.set()
                    return real_final.__func__(say)
                V.Viewer._say_final = staticmethod(spy)
                try:
                    run_for(990)
                    BACKEND.gate.set()
                    reached.wait(10)
                    timer = the_threshold(t0, 1.0)
                    sublime._delayed.remove(timer)
                    sublime._now[0] = timer[0]
                    timer[2]()
                finally:
                    V.Viewer._say_final = real_final
            elif arm == "rs10":
                run_for(500)
                BACKEND.geometry_fails = True
                BACKEND.gate.set()
                wait_for(lambda: viewer._reload_hold == "failed", 20)
                run_for(600)
            elif arm == "rs11":
                timer = the_threshold(t0, 1.0)
                sublime._delayed.remove(timer)
                sublime._now[0] = timer[0]
                V.sublime.retired = True
                try:
                    timer[2].__wrapped__()  # past the host's own wrapper
                finally:
                    V.sublime.retired = False
                retired = (view.get_status("pdfpane"), viewer._count_owner)
                view.valid = False
                try:
                    timer[2]()
                finally:
                    view.valid = True
                # An invalid view's line reaches no view: what it must not
                # do either is take the line (the owner).
                invalid = (view.get_status("pdfpane"), viewer._count_owner)
            else:
                ticks_for(viewer, 960)
                before = view.get_status("pdfpane")
                if arm == "rs7":
                    # A clone with no place when the line is written: the
                    # model makes a clone's place at its next tick or
                    # timer (sync_wanted), so it is taken away just before
                    # the threshold's timer, run by hand.
                    viewer.places.pop(other.id(), None)
                    timer = the_threshold(t0, 1.0)
                    sublime._delayed.remove(timer)
                    sublime._now[0] = timer[0]
                    timer[2]()
                    placeless = other.id() not in viewer.places
                ticks_for(viewer, 120)
                at = (view.get_status("pdfpane"), other.get_status("pdfpane"),
                      placeless if arm == "rs7" else None)
                ticks_for(viewer, 600)
                during = (view.get_status("pdfpane"),
                          other.get_status("pdfpane"))
                if arm == "rs6f":
                    BACKEND.geometry_fails = True
                elif arm == "rs6d":
                    viewer._drop_text()     # the answer will be stale
        finally:
            BACKEND.gate.set()
            V.R.LoadProgress = real_progress
            type(BACKEND).geometry_progress = True
        try:
            wait_for(lambda: viewer._count_owner is None and (
                arm == "rs6d" or viewer._reload_hold != ("reading", gen)), 20)
            run_for(1000)
            tick(viewer)
        finally:
            BACKEND.geometry_fails = False
    after = view.get_status("pdfpane")
    shown_from = said.index(line) if line in said else None
    later = said[shown_from + 1:] if shown_from is not None else []
    pages_later = [value for value in later if value.startswith("Page")]
    if arm == "rs4":
        numbers = [int(value.split(" -- ")[1].split(" of ")[0])
                   for value in later if " pages read" in value
                   and "laying" not in value]
        check("%s: the page line, the counts before the line dropped, %r at "
              "1 s, then 40 and 60 -- never lower than one shown (the "
              "threshold reading progress.done live)" % (tag, line),
              early == [False, False] and said[0] == line
              and numbers[:2] == [40, 60] and numbers == sorted(numbers),
              repr((early, said[:5])))
        return
    if arm in ("rs5", "rs10", "rs11"):
        extra = {"rs5": True,
                 "rs10": viewer._reload_hold == "failed" and name in err(view),
                 "rs11": arm == "rs11" and (retired, invalid)
                 == ((page_line, None), (page_line, None))}[arm]
        check("%s: no loading line at all (%s)" % (tag, {
              "rs5": "no `ended` guard",
              "rs10": "the timer's guard without the hold and the read's end",
              "rs11": "the timer's own guard lacking retired or is_valid"}[
              arm]), line not in said and extra and after.startswith("Page"),
              repr((said[:4], extra, after)))
        return
    if arm in ("rs6s", "rs6f", "rs6d"):
        check("%s: the line shown, then the owner gone, the page line written "
              "once after it%s (`_count_owner` kept)" % (
                  tag, ", the failure's line" if arm == "rs6f" else ""),
              during[0] == line and viewer._count_owner is None
              and len(pages_later) == 1 and after.startswith("Page")
              and (arm != "rs6f" or name in err(view)),
              repr((during, viewer._count_owner, later, err(view))))
        return
    check("%s: the page line to 1 s; %r at 1 s on the tab and the clone "
          "(placeless); no page line from then to the landing, then once "
          "(%s)" % (tag, line, {
              "rs1": "no threshold post", "rs2": "the line only when counted",
              "rs7": "live_places for the line"}[arm]),
          before == page_line and at[:2] == (line, line)
          and (arm != "rs7" or at[2]) and during == (line, line)
          and len(pages_later) == 1 and later[-1].startswith("Page")
          and (arm != "rs2" or not any(" pages read" in value
                                       for value in later)),
          repr((before, at, during, later)))


# ------------------------------------------- F15: another distribution

# F15 (design-min, rows M6, M11-M14): a PDF inside another WSL distribution
# than the default one mutool runs in. The world: a WSL-mode MuPDF -- a
# stand-in wsl.exe that logs its argv and runs this machine's mutool --
# published for the row; a path under F15_SHARE/<X>/ reads as inside WSL's
# X (renderer._wsl_unc), its rest the real path; WSL's default distribution
# is renderer.wsl_distro faked -- names no machine has -- since sys.platform
# cannot be faked while real tools spawn (_hidden's STARTUPINFO).

F15_SHARE = os.path.join(ROOT, "f15 share")
F15_WSL = os.path.join(ROOT, "f15 wsl.exe")
F15_LOG = os.path.join(ROOT, "f15 wsl runs.log")


class _F15Match:
    """_wsl_unc's match for a path under F15_SHARE/<X>/: X, and the real
    path as the rest."""

    def __init__(self, path):
        self.path = path

    def group(self, n):
        if n == 1:
            return os.path.relpath(self.path, F15_SHARE).split(os.sep)[0]
        return self.path.lstrip("/")


@contextlib.contextmanager
def f15_world(answer):
    """The row's world (above); WSL's default distribution is `answer[0]`,
    a failed ask while it is None. Yields (asks, entered, ui): the answers
    given, every path apply_annotations was entered for, and the answers
    given on the UI thread (a save's; the workers' refusals ask too)."""
    os.makedirs(F15_SHARE, exist_ok=True)
    with open(F15_WSL, "w") as fh:
        fh.write('#!/bin/sh\necho "$*" >> "%s"\n[ "$1" = "-e" ] && shift\n'
                 'exec "$@"\n' % F15_LOG)
    os.chmod(F15_WSL, 0o755)
    open(F15_LOG, "w").close()
    asks, entered, ui = [], [], []
    mutool = REAL.tools["mutool"]

    class Wsl(R.MuPdfBackend):
        def apply_annotations(self, pdf, *args, **kwargs):
            entered.append(pdf)
            return R.MuPdfBackend.apply_annotations(self, pdf, *args,
                                                    **kwargs)
    backend = Wsl({"mutool": R.ToolSpec(
        "mutool", [F15_WSL, "-e"] + list(mutool.argv), "wsl",
        mutool.version)})

    def wsl_distro(report=None):
        asks.append(answer[0])
        if threading.current_thread() is threading.main_thread():
            ui.append(answer[0])
        if answer[0] is None:
            if report is not None:
                report.append(R.Reason(R.NOT_NAMED))
            return ""
        return answer[0]
    real_unc = R._wsl_unc

    def wsl_unc(path):
        if path.startswith(F15_SHARE + os.sep):
            return _F15Match(path)
        return real_unc(path)
    saved = V._backend, R.wsl_distro, R._wsl_unc
    V._backend, R.wsl_distro, R._wsl_unc = backend, wsl_distro, wsl_unc
    R.forget_default()
    try:
        yield asks, entered, ui
    finally:
        V._backend, R.wsl_distro, R._wsl_unc = saved
        R.forget_default()


def f15_copy(distro, name="a.pdf", source=FIXTURE):
    """A copy of `source` inside WSL's `distro` (F15_SHARE/<distro>/)."""
    parent = os.path.join(F15_SHARE, distro)
    os.makedirs(parent, exist_ok=True)
    path = os.path.join(tempfile.mkdtemp(prefix="case ", dir=parent), name)
    shutil.copy(source, path)
    return path


def f15_runs_naming(path):
    """The stand-in wsl.exe's runs that named `path`."""
    with open(F15_LOG) as fh:
        return [line for line in fh if path in line]


F15_S1 = ("a.pdf is inside WSL's Debian, and PdfPane runs mutool in your "
          "default WSL distribution, Ubuntu-F15: set mutool_path to a Windows "
          "mutool (or put one on PATH and restart Sublime), then close every "
          "tab of a.pdf and open it again; or open it from a mount of Debian "
          "inside Ubuntu-F15 (a \\\\wsl.localhost\\Ubuntu-F15\\... path)")
F15_S2 = ("a.pdf is inside WSL's Debian, and WSL could not be asked for its "
          "default distribution, where PdfPane runs mutool (WSL did not name "
          "its default distribution); PdfPane asks again next time")
#: The bar forms of S1 and S2 (his "shorter line", 2026-11-24): the file
#: and both distributions; the console keeps the whole sentence.
F15_S1_BRIEF = ("a.pdf is inside WSL's Debian, PdfPane runs mutool in "
                "Ubuntu-F15 -- see the console")
F15_S2_BRIEF = ("a.pdf is inside WSL's Debian, and WSL could not be asked "
                "for its default distribution -- see the console")
F15_S3 = ("PdfPane: your 2 marks are not in a.pdf yet -- the last save "
          "attempt found it in a WSL distribution other than your default "
          "(see the console); ")
F15_S3_UNASKED = ("PdfPane: your 2 marks are not in a.pdf yet -- the last "
                  "save attempt found it in WSL, which could not be asked for "
                  "its default distribution (see the console); ")


@row(1501)
def _():
    """F15 M6, the save: a tab of WSL's Debian loads while Debian is the
    default -- the cache holds the load's answer, not reset -- then only
    WSL's next answer changes (Ubuntu-F15); ctrl+s asks afresh and is
    refused: apply_annotations never entered, the mark pending, the file
    untouched, the tab dirty. A drive-path tab's save asks nothing and
    writes. Revert: the check_document line removed (the flush passes on
    the cache and writes Ubuntu-F15's file at that path -- here the same
    file -- and the mark is booked)."""
    answer = ["Debian"]
    with f15_world(answer) as (asks, entered, ui):
        path = f15_copy("Debian")
        view, viewer = open_tab(path)
        loaded_asks, cached = len(asks), R._default
        before = annots(path)
        answer[0] = "Ubuntu-F15"
        mark(viewer)
        del ui[:]
        ctrl_s(view)
        check("row 1501 F15 M6: the load asked once and kept Debian",
              loaded_asks == 1 and cached == "Debian",
              repr((asks, cached)))
        check("row 1501 F15 M6: ctrl+s asks afresh and is refused: "
              "apply_annotations never entered, the mark pending, the file "
              "untouched, the tab dirty",
              ui == ["Ubuntu-F15"] and entered == []
              and unwritten(view) == 1
              and annots(path) == before and view.is_dirty(),
              repr((ui, asks, entered, unwritten(view), view.is_dirty())))
        other = copy_of("f15 drive.pdf")
        drive_view, drive_viewer = open_tab(other)
        written = annots(other)
        mark(drive_viewer)
        del ui[:]
        ctrl_s(drive_view)
        check("row 1501 F15 M6: a drive-path tab's save asks nothing and "
              "writes its mark",
              ui == [] and annots(other) == written + 1
              and entered == [other] and not drive_viewer.pending,
              repr((ui, entered, annots(other), written)))


def f15_refused_save(answer, at_save, marks=2):
    """M13's staging: a Debian tab loaded while Debian is the default, a
    clone of it, `marks` marks, then WSL answers `at_save`, and ctrl+s.
    Returns (view, its clone, viewer, path, what the console printed)."""
    path = f15_copy("Debian")
    view, viewer = open_tab(path)
    other = clone(view)
    for _ in range(marks):
        mark(viewer)
    answer[0] = at_save
    printed = console(lambda: ctrl_s(view))
    return view, other, viewer, path, printed


@row(1502)
def _():
    """F15 M13, the save's surfaces: M6's staging, 2 marks -> the save net's
    reason "distro", S3's line, the console's line with S1; the ask
    failing at the save -> "distro unasked", its line with S2; the no-Viewer
    forms of both on the tab kept after Don't Save (its load refused the
    same way): "they stay in this tab"; "PdfPane: Reload, then save again";
    that kept tab's own line the refusal's bar form, the console its whole
    sentence (his "shorter line", 2026-11-24).
    Revert: _failed_cause without distro_cause ("unwritable ... when it can
    be written"); own_line without the brief (the tab's line whole)."""
    for at_save, said, want, without, brief in (
            ("Ubuntu-F15", F15_S1, F15_S3, "they stay in this tab",
             F15_S1_BRIEF),
            (None, F15_S2, F15_S3_UNASKED,
             "PdfPane: Reload, then save again", F15_S2_BRIEF)):
        reset()
        answer = ["Debian"]
        with f15_world(answer) as (asks, entered, ui):
            view, heir, viewer, path, printed = f15_refused_save(answer,
                                                                 at_save)
            with_viewer = {"Ubuntu-F15": "Save As writes them to a copy on "
                           "a Windows drive", None: "save again"}[at_save]
            check("row 1502 F15 M13 (%s): S3's line, the console's line"
                  % at_save,
                  line(view) == want + with_viewer
                  and V.save_reason(view)[0] == ("distro" if at_save
                                                 else "distro unasked")
                  and "PdfPane: could not write the annotations into a.pdf "
                  "(%s) -- they are still unsaved" % said in printed
                  and entered == [],
                  repr((line(view), V.save_reason(view), printed[-600:])))
            printed = console(lambda: (
                close(view, "nein"),
                wait_for(lambda: not heir.valid or err(heir)),
                run_for(500)))
            check("row 1502 F15 M13 (%s): the kept tab's no-Viewer form"
                  % at_save,
                  is_kept(heir) and line(heir) == want + without
                  and unwritten(heir) == 2,
                  repr((is_kept(heir), line(heir), err(heir), unwritten(heir),
                        V.save_reason(heir), V.save_reason(view),
                        line(view))))
            check("row 1502 F15 M13 (%s): the kept tab's own line is the "
                  "bar form, the console the whole sentence" % at_save,
                  err(heir) == "PdfPane: could not open a.pdf -- " + brief
                  and "PdfPane: %s: %s" % (path, said) in printed,
                  repr((err(heir), printed[-600:])))


@row(1503)
def _():
    """F15 M14: Save As of M13's refused tab to a drive path writes the
    marks into the copy and asks nothing. Revert: check_document placed
    before flush_pending's Save As branch (the Save As refused too)."""
    answer = ["Debian"]
    with f15_world(answer) as (asks, entered, ui):
        view, _clone, viewer, path, printed = f15_refused_save(
            answer, "Ubuntu-F15")
        before = annots(path)
        target = os.path.join(folder(), "f15 copy.pdf")
        del ui[:]
        save_as(view, target)
        check("row 1503 F15 M14: Save As to a drive writes both marks into "
              "the copy, asking nothing; the PDF untouched",
              os.path.isfile(target) and annots(target) == before + 2
              and ui == [] and annots(path) == before
              and unwritten(view) == 0,
              repr((annots(target), before, ui, unwritten(view), STATUS)))


@row(1504)
def _():
    """F15 M11, the open: a plain (unencrypted) Debian PDF opened while
    Ubuntu-F15 is the default -> the bar's "PdfPane: could not open a.pdf
    -- <S1's bar form>" (his "shorter line", 2026-11-24), the console's two
    lines with S1 whole, no password-probe line, and no run names the
    document; the same with the ask failing: S2's bar form, S2 whole on
    the console. Reverts: OtherDistro without `said` (the bar reads "--
    see the console"); own_line without the brief (the bar says S1
    whole)."""
    for default, whole, brief in (("Ubuntu-F15", F15_S1, F15_S1_BRIEF),
                                  (None, F15_S2, F15_S2_BRIEF)):
        reset()
        answer = [default]
        with f15_world(answer) as (asks, entered, ui):
            path = f15_copy("Debian", source=SMALL)
            del STATUS[:]
            printed = console(lambda: (
                V._open_pdf(WIN, path, False, None),
                wait_for(lambda: any("could not open" in m for m in STATUS)),
                run_for(500)))
            check("row 1504 F15 M11 (%s): the bar says the bar form"
                  % default,
                  "PdfPane: could not open a.pdf -- " + brief in STATUS
                  and not any(whole in m for m in STATUS), repr(STATUS))
            check("row 1504 F15 M11 (%s): the console's two lines, whole, "
                  "no probe line" % default,
                  "PdfPane: %s: %s" % (path, whole) in printed
                  and "PdfPane: could not open %s\n  %s" % (path, whole)
                  in printed
                  and "probe failed for another reason" not in printed,
                  printed[-800:])
            check("row 1504 F15 M11 (%s): no run names the document"
                  % default,
                  f15_runs_naming(path) == [], repr(f15_runs_naming(path)))


@row(1505)
def _():
    """F15 M12, a loaded tab's surfaces: a Debian tab loads on the cache
    "Debian"; WSL then answers Ubuntu-F15, and another document's refusal
    refreshes the cache; a page not yet drawn -> "could not draw page(s) N
    -- see the console", S1 in the console; a Reload of the unchanged file
    -> pdfpane_err "PdfPane: could not read a.pdf again (<S1's bar form>)";
    the file changed -> the declined line with S1's bar form; each with S1
    whole on the console (his "shorter line", 2026-11-24). Reverts:
    Backend.path back to win_to_wsl (the reads go on); declined.reason
    without the brief (both lines carry S1 whole)."""
    answer = ["Debian"]
    with f15_world(answer) as (asks, entered, ui):
        path = f15_copy("Debian")
        view, viewer = open_tab(path)
        answer[0] = "Ubuntu-F15"
        try:
            V.backend().path(f15_copy("Other", "b.pdf"))
            refreshed = False
        except Exception as e:
            refreshed = getattr(e, "distro_cause", None) == "distro"
        check("row 1505 F15 M12: another document's refusal refreshes the "
              "cache", refreshed and R._default == "Ubuntu-F15",
              repr((refreshed, R._default, asks)))
        viewer.cache.clear()
        viewer._html.clear()
        printed = console(lambda: (viewer._wake_workers(),
                                   wait_for(lambda: err(view)), run_for(300)))
        drawn = err(view) or ""
        check("row 1505 F15 M12: a page not drawn: the bar sends to the "
              "console, which says S1",
              drawn.startswith("PdfPane: could not draw page(s) ")
              and drawn.endswith(" -- see the console")
              and F15_S1 in printed, repr((drawn, printed[-400:])))
        printed = console(lambda: (
            reload_tab(view),
            wait_for(lambda: "again" in (err(view) or "")),
            run_for(300)))
        reloaded = "PdfPane: reload of %s failed: %s" % (path, F15_S1)
        check("row 1505 F15 M12: a Reload of the unchanged file: the bar "
              "form, S1 whole on the console",
              err(view) == "PdfPane: could not read a.pdf again (%s)"
              % F15_S1_BRIEF and reloaded in printed,
              repr((err(view), printed[-600:])))
        rewritten(path)

        def changed():
            tick(viewer)
            tick(viewer)
            wait_for(lambda: viewer.disk[0] != "reloading", 20)
            run_for(300)
        printed = console(changed)
        check("row 1505 F15 M12: the file changed: the declined line with "
              "S1's bar form, S1 whole on the console",
              view.get_status(V.declined.DISK_STATUS)
              == "PdfPane: a.pdf changed on disk and could not be read (%s) "
              "-- PdfPane: Reload tries again" % F15_S1_BRIEF
              and reloaded in printed,
              repr((view.get_status(V.declined.DISK_STATUS), viewer.disk,
                    printed[-600:])))


# ------------------------- class 1 (A) and (B): the walk's page, the tab's read

# A reviewed page: highlights, each with a comment, appended through mutool
# by a script that holds its Page (`texts` is put in as a JSON literal).
HIGHLIGHTS_JS = """
var doc = Document.openDocument(scriptArgs[0]);
var page = doc.loadPage(0);
var texts = /*TEXTS*/[];
for (var i = 0; i < texts.length; i++) {
	var y = 760 - (i % 60) * 11;
	var a = page.createAnnotation("Highlight");
	a.setQuadPoints([[50, y, 400, y, 50, y + 10, 400, y + 10]]);
	a.setColor([1, 1, 0]);
	a.setContents(texts[i]);
	a.update();
}
doc.save(scriptArgs[0], "incremental");
"""


def commented_highlights(path, n, seed=1506):
    """`n` highlights on page 1 of `path`, each with a comment of 20-400
    characters (seeded): the class-1 triage's (A) page."""
    import json
    import random
    import subprocess
    rng = random.Random(seed)
    texts = ["".join(rng.choice("abcdefgh ") for _ in range(
        rng.randint(20, 400))) for _ in range(n)]
    js = os.path.join(folder(), "highlights.js")
    with open(js, "w", encoding="utf-8") as fh:
        fh.write(HIGHLIGHTS_JS.replace("/*TEXTS*/[]", json.dumps(texts)))
    subprocess.run(REAL.argv("mutool", "run", js, path), capture_output=True,
                   timeout=120, check=True)


# A collection forced at the first record of each page the walk reads, and
# the freed memory reused: what MuJS's own GC does when a cycle lands in the
# walk (triage (A): its 10-line reproduction, rc 139 3/3 unheld, 0 held).
GC_AT_FIRST_RECORD = (
    ' if (j === 0) { gc(); var junk = []; for (var k = 0; k < 2000; k++)'
    ' junk.push({s: Array(50).join("y") + k}); gc(); }')


@contextlib.contextmanager
def gc_in_walk():
    """The flush script and R-B's read with GC_AT_FIRST_RECORD planted at
    the top of readMark (the walk's reader; _ANNOTS_JS left alone)."""
    head = "function readMark(i, j, a) {"
    saved = R._FLUSH_JS, R._RECORDS_JS
    for script in saved:
        if script.count(head) != 1:
            raise RuntimeError("gc_in_walk: readMark is not once in a script")
    R._FLUSH_JS, R._RECORDS_JS = (script.replace(head, head
                                                 + GC_AT_FIRST_RECORD)
                                  for script in saved)
    try:
        yield
    finally:
        R._FLUSH_JS, R._RECORDS_JS = saved


CROWDS = [(route, crowd, notes, planted)
          for route in ("in place", "W1")
          for crowd, notes, planted in (("control", 5, False),
                                        ("reviewed", 200, False),
                                        ("reviewed, GC planted", 60, True))]


@row(1506, CROWDS)
def _(route, crowd, notes, planted):
    """Class-1 triage (A): one highlight saved on a page of `notes`
    commented highlights, in place and through W1 (REAL.w1_applies forced
    true: on Linux the real _W1_SH runs through sh natively). The walk after
    the save read the page's annotations without holding the Page
    (`d.loadPage(p).getAnnotations()`), MuJS's GC freed it mid-walk, and
    mutool died of SIGSEGV after SAVED: through W1 the mark stayed pending
    under "unwritable"; in place it was written but not booked (made 0, "could
    not be read back"). "reviewed": 200 comments, which crashed on master
    as the harness runs it; "GC planted": 60, a collection forced in the
    walk (gc_in_walk). Control: 5 comments. Revert: the walk's
    `var pg = d.loadPage(p)` back to the unheld call (each reviewed arm
    red)."""
    tag = "row 1506 (A) %s, %d %s" % (route, notes, crowd)
    path = copy_of("crowd %s %d.pdf" % (route, notes), SMALL)
    commented_highlights(path, notes)
    before = annots(path)
    if route == "W1":
        REAL.w1_applies = lambda pdf: True
    try:
        view, viewer = open_tab(path)
        annots_ready(viewer)
        mark(viewer)
        del STATUS[:]
        with gc_in_walk() if planted else contextlib.nullcontext():
            printed = console(lambda: ctrl_s(view))
        after = annots(path)
        print("ROW1506 %s: file %d->%d pending=%d made=%d dirty=%s line=%r"
              % (tag, before, after, len(viewer.pending), len(viewer.made),
                 view.is_dirty(), line(view)))
        check("%s: the mark written once and booked, nothing pending, no "
              "save line, nothing 'could not be read back' (the walk holds "
              "its page)" % tag,
              before == notes and after == before + 1 and not viewer.pending
              and len(viewer.made) == 1 and not line(view)
              and "could not be read back" not in printed
              and "Segmentation" not in printed,
              repr((before, after, len(viewer.pending), len(viewer.made),
                    line(view), printed.strip()[-300:])))
    finally:
        REAL.__dict__.pop("w1_applies", None)


@contextlib.contextmanager
def annots_read_planted(arm):
    """The tab's own annotations read (_ANNOTS_JS) made to fail: "timed
    out" -- a spin at its start, and that one script's run given 1 s;
    "exit" -- a throw before page 2, so mutool exits 1 after page 1's marks
    (a partial list). "control": as shipped."""
    if arm == "control":
        yield
        return
    marker = "/*PLANTED %s*/" % arm
    real_js, real_run = R._ANNOTS_JS, R.run
    if arm == "timed out":
        head = "if (locked) {"
        plant = marker + _spin(3000) + "\n" + head
    else:
        head = "\t\tvar page = doc.loadPage(i);"
        plant = ("\t\t" + marker + 'if (i === 1) throw new Error("planted");'
                 "\n" + head)
    if real_js.count(head) != 1:
        raise RuntimeError("annots_read_planted: %r is not once" % head)
    R._ANNOTS_JS = real_js.replace(head, plant)

    def run(argv, *args, **kwargs):
        scripts = [a for a in argv if str(a).endswith(".js")]
        if arm == "timed out" and scripts:
            try:
                with open(scripts[0], encoding="utf-8") as fh:
                    ours = marker in fh.read()
            except OSError:
                ours = False
            if ours:
                kwargs["timeout"] = 1
        return real_run(argv, *args, **kwargs)
    R.run = run
    try:
        yield
    finally:
        R._ANNOTS_JS, R.run = real_js, real_run


@row(1507, [("control",), ("timed out",), ("exit",)])
def _(arm):
    """Class-1 triage (B): the tab's own annotations read, after a save,
    ends in a timeout or a non-zero exit. annotations() never looked at
    either, so the cut output (none on a timeout, page 1's marks before an
    exit) was read as the file's whole answer: _validate_marks hid the
    pending edit and removal of page 2's notes, said "2 of your change(s)
    do not fit", and ctrl+z answered STALE. Now it raises, and
    _deliver_annots's error branch keeps the read it had, validates nothing,
    and says "could not read annotations" on the console. Control: the same
    read as shipped. Revert: annotations() without its rc/timeout check
    (both planted arms red)."""
    tag = "row 1507 (B) %s" % arm
    path = copy_of("read %s.pdf" % arm, SMALL)
    saved_notes(path, ["gamma"])
    saved_notes(path, ["alpha", "beta"], page=1)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    mark(viewer)
    ctrl_s(view)                    # one mark saved this session: `made`
    annots_ready(viewer)
    made = len(viewer.made)
    viewer.note_annotation(record_of(viewer, "alpha", 1), "alpha, edited")
    viewer.remove_annotation(record_of(viewer, "beta", 1))
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [(72.0, 300.0, 200.0, 318.0)], "",
        V.HIGHLIGHT_COLOUR))
    held_before = sum(len(v) for v in viewer.annots_by_page.values())
    sync_before = view.get_status("pdfpane_sync") or ""
    del STATUS[:]

    def read_again_on_the_worker():
        viewer.annots_state = "absent"
        viewer.start_annots()
        wait_for(lambda: viewer.annots_state in ("ready", "failed"), 20)
        run_for(300)
    with annots_read_planted(arm):
        printed = console(read_again_on_the_worker)
    stale = [(m.op, m.stale) for m in viewer.pending]
    sync = view.get_status("pdfpane_sync") or ""
    on_disk = len(REAL.annotations(path))
    held = sum(len(v) for v in viewer.annots_by_page.values())
    pending = list(viewer.pending)
    del viewer.pending[:]           # ctrl+z: past the pending ops, to `made`
    answer = viewer.undo_mark()
    viewer.pending[:] = pending
    bar = " | ".join(STATUS)
    print("ROW1507 %s: made=%d file_has=%d held %d->%d annots_state=%s "
          "stale=%r ctrl+z=%s sync %r -> %r bar=%r console=%r"
          % (tag, made, on_disk, held_before, held, viewer.annots_state,
             stale, "STALE" if answer is V.STALE else type(answer).__name__,
             sync_before, sync, bar, printed.strip()[-300:]))
    hides_nothing = (made == 1 and on_disk == 4 and held == on_disk
                     and not any(s for _, s in stale)
                     and "do not fit" not in sync and sync == sync_before
                     and answer is not V.STALE)
    if arm == "control":
        check("%s: the read as shipped holds the file's marks, nothing "
              "hidden, nothing said" % tag,
              hides_nothing and viewer.annots_state == "ready"
              and "could not read annotations" not in printed,
              repr((held, on_disk, stale, sync, printed.strip()[-200:])))
    else:
        reason = "timed out after 1s" if arm == "timed out" \
            else "Error: planted"
        check("%s: the failed read keeps the tab's read -- nothing hidden, "
              "no 'do not fit', ctrl+z not STALE -- and the console says "
              "it could not read the annotations, and why" % tag,
              hides_nothing and viewer.annots_state == "failed"
              and "PdfPane: could not read annotations: " in printed
              and reason in printed and os.path.basename(path) in printed,
              repr((held, on_disk, stale, sync, printed.strip()[-300:])))


# ------------------------------- undo's line (2026-11-25; RV9905, class 1)

# ctrl+z and ctrl+y say what the next save does (docs/PLAN.md "undo's
# line"). Each row reads the line the real command says, then saves -- with
# one more mark elsewhere, so the save truly runs and writes -- and asserts
# what the file holds after it.

def said_by(view, command):
    """The bar lines one run of the real command (P.PdfPaneUndoMarkCommand
    or P.PdfPaneRedoMarkCommand) says."""
    del STATUS[:]
    command(view).run(None)
    return list(STATUS)


def mark_elsewhere(viewer):
    """A highlight away from mark()'s, so a save has something to write."""
    viewer.add_pending(R.PageAnnotation(
        0, "Highlight", [ELSEWHERE], "", V.HIGHLIGHT_COLOUR))


def highlights_in(path):
    return sum(1 for a in REAL.annotations(path) if a.kind == "Highlight")


def stale_made(name):
    """A highlight saved this session whose number then names another mark
    ("took the number": object b moved into the highlight's object a, as a
    renumbering by another program leaves it), the file read and claimed
    again: `made`'s entry is unfit (row 198's second arm). Returns (path,
    view, viewer)."""
    path = copy_of(name, SMALL)
    saved_notes(path, ["took the number"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    other = record_of(viewer, "took the number")
    mark(viewer)
    ctrl_s(view)
    run_for(1500)
    move_into(path, viewer.made[-1].obj, other.obj)
    viewer.stat()
    read_again(viewer, path)
    return path, view, viewer


def stale_undone(name):
    """A saved highlight's removal undone into `undone`, then its number
    names another mark, the file read and claimed again: the undone removal
    is stale (row 198's first arm). Returns (path, view, viewer)."""
    rect = (72.0, 300.0, 200.0, 318.0)
    path = copy_of(name, SMALL)
    REAL.write_annotations(path, [R.PageAnnotation(
        0, "Highlight", [rect], "", (1.0, 1.0, 0.0))])
    saved_notes(path, ["took the number"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    high = [a for a in viewer.annots_by_page[0] if a.kind == "Highlight"][0]
    other = record_of(viewer, "took the number")
    viewer.remove_annotation(high)
    viewer.undo_mark()
    move_into(path, high.obj, other.obj)
    viewer.stat()
    read_again(viewer, path)
    return path, view, viewer


@row(1511)
def _():
    """RV9905: ctrl+z right after Remove on a saved note takes the removal
    back -- it says the note is kept, Remove's own line ("will be removed
    -- ctrl+s to do it") is taken down with it (review F1), and the next
    save keeps it. Reverts: the "remove" wording for every "remove" op
    ("will be removed on the next save" for a removal that was just taken
    back); no clear of Remove's line (it stays SYNC_STATUS_MS)."""
    path = copy_of("undo removal.pdf", SMALL)
    saved_notes(path, ["alpha", "beta"], page=1)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.remove_annotation(record_of(viewer, "beta", 1))
    said = said_by(view, P.PdfPaneUndoMarkCommand)
    sync = view.get_status("pdfpane_sync")
    viewer.note_annotation(record_of(viewer, "alpha", 1), "alpha2")
    ctrl_s(view)
    run_for(1500)
    in_file = sorted(a.contents for a in REAL.annotations(path))
    print("row 1511: ctrl+z said %r (sync line %r); file after the save %r"
          % (said, sync, in_file))
    check("row 1511: ctrl+z after Remove says the note is kept, Remove's "
          "line goes, and the next save keeps it",
          said == ["PdfPane: text kept -- ctrl+y to remove it"]
          and sync == "" and in_file == ["alpha2", "beta"]
          and not viewer.pending,
          repr((said, sync, in_file, ops(viewer))))


@row(1512)
def _():
    """ctrl+z twice on a highlight saved this session: the first queues its
    removal and says so (true: a save would remove it), the second takes the
    removal back -- it says the highlight is kept, and the next save keeps
    it. Revert: the "remove" wording for every "remove" op (the second
    ctrl+z says "will be removed on the next save" too)."""
    path = copy_of("undo twice.pdf", SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    ctrl_s(view)
    run_for(1500)
    written = highlights_in(path)
    first = said_by(view, P.PdfPaneUndoMarkCommand)
    second = said_by(view, P.PdfPaneUndoMarkCommand)
    mark_elsewhere(viewer)
    ctrl_s(view)
    run_for(1500)
    after = highlights_in(path)
    print("row 1512: first %r second %r; highlights %d -> %d"
          % (first, second, written, after))
    check("row 1512: ctrl+z twice on a saved highlight: \"will be removed\", "
          "then \"kept\"; the next save keeps it",
          written == 1 and first == [
              "PdfPane: highlight will be removed on the next save -- ctrl+z "
              "again to keep it"]
          and second == ["PdfPane: highlight kept -- ctrl+y to remove it"]
          and after == 2 and not viewer.pending,
          repr((first, second, written, after)))


@row(1513)
def _():
    """ctrl+z after editing a saved note's text takes the edit back: it
    says the note is back to its saved text (not that the note was taken
    back), and the next save keeps the saved text. Revert: the add's
    wording for an edit ("took back one text" -- the note is still there)."""
    path = copy_of("undo edit.pdf", SMALL)
    saved_notes(path, ["alpha"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.note_annotation(record_of(viewer, "alpha"), "alpha, edited")
    said = said_by(view, P.PdfPaneUndoMarkCommand)
    mark_elsewhere(viewer)
    ctrl_s(view)
    run_for(1500)
    print("row 1513: ctrl+z said %r; notes after the save %r, highlights %d"
          % (said, notes_in(path), highlights_in(path)))
    check("row 1513: ctrl+z after an edit says the note is back to what is "
          "saved; the next save keeps the saved text",
          said == ["PdfPane: the note is back to what is saved -- ctrl+y to "
                   "put the edit back"]
          and notes_in(path) == ["alpha"] and highlights_in(path) == 1
          and not viewer.pending,
          repr((said, notes_in(path), highlights_in(path))))


@row(1514)
def _():
    """ctrl+y after ctrl+z took an edit back puts the EDIT back: it says
    so (not that the note was put back -- it never left), and the next save
    writes the edited text. Revert: the add's wording for an edit ("put
    back one text")."""
    path = copy_of("redo edit.pdf", SMALL)
    saved_notes(path, ["alpha"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    viewer.note_annotation(record_of(viewer, "alpha"), "alpha, edited")
    P.PdfPaneUndoMarkCommand(view).run(None)
    said = said_by(view, P.PdfPaneRedoMarkCommand)
    ctrl_s(view)
    run_for(1500)
    print("row 1514: ctrl+y said %r; notes after the save %r"
          % (said, notes_in(path)))
    check("row 1514: ctrl+y of an edit says the edit is back; the next save "
          "writes it",
          said == ["PdfPane: put back the note's edit"]
          and notes_in(path) == ["alpha, edited"] and not viewer.pending,
          repr((said, notes_in(path))))


@row(1515)
def _():
    """ctrl+z refused on a saved highlight whose number another program
    gave to another mark (M3, K6): the line says it was not taken back, and
    promises nothing of a save -- the next save tries nothing for it, lists
    nothing, and the mark that took the number stays. Revert: the read's
    hiding line ("a save tries them against the file and lists any that no
    longer fit")."""
    path, view, viewer = stale_made("undo stale.pdf")
    said = said_by(view, P.PdfPaneUndoMarkCommand)
    mark_elsewhere(viewer)
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    print("row 1515: ctrl+z said %r; notes after the save %r, highlights %d"
          % (said, notes_in(path), highlights_in(path)))
    check("row 1515: a refused ctrl+z says \"not taken back\" and promises "
          "no save; the save lists nothing and keeps the other mark",
          said == ["PdfPane: your last saved mark no longer fits undo "
                   "stale.pdf (it was changed by another program) -- not "
                   "taken back"]
          and notes_in(path) == ["took the number"]
          and highlights_in(path) == 1 and not viewer.pending
          and "no longer fit" not in printed,
          repr((said, notes_in(path), highlights_in(path), printed[-200:])))


@row(1516)
def _():
    """ctrl+y refused on an undone removal whose mark's number another
    program gave to another mark (M3, K6): the line says it was not put
    back, and promises nothing of a save -- the next save removes nothing
    and lists nothing. Revert: the read's hiding line."""
    path, view, viewer = stale_undone("redo stale.pdf")
    said = said_by(view, P.PdfPaneRedoMarkCommand)
    mark_elsewhere(viewer)
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    print("row 1516: ctrl+y said %r; notes after the save %r, highlights %d"
          % (said, notes_in(path), highlights_in(path)))
    check("row 1516: a refused ctrl+y says \"not put back\" and promises no "
          "save; the save removes nothing and lists nothing",
          said == ["PdfPane: that change no longer fits redo stale.pdf (it "
                   "was changed by another program) -- not put back"]
          and notes_in(path) == ["took the number"]
          and highlights_in(path) == 1 and not viewer.pending
          and "no longer fit" not in printed,
          repr((said, notes_in(path), highlights_in(path), printed[-200:])))


@row(1517, [("undo an add",), ("redo an add",), ("redo a removal",),
            ("nothing to redo",), ("nothing to undo",),
            ("nothing left to undo",)])
def _(arm):
    """The lines that were already true stay so, each against what the
    next save writes: ctrl+z of a pending highlight ("took back"; not
    written), its ctrl+y ("put back"; written), ctrl+y of a taken-back
    removal ("removing"; removed), and the three "nothing" lines (nothing
    changes)."""
    path = copy_of("true %s.pdf" % arm, SMALL)
    if arm in ("redo a removal", "nothing left to undo"):
        saved_notes(path, ["alpha", "beta"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    if arm == "undo an add":
        mark(viewer)
        said = said_by(view, P.PdfPaneUndoMarkCommand)
        want = ["PdfPane: took back one highlight -- ctrl+y to put it back"]
        wrote = 0
    elif arm == "redo an add":
        mark(viewer)
        P.PdfPaneUndoMarkCommand(view).run(None)
        said = said_by(view, P.PdfPaneRedoMarkCommand)
        want = ["PdfPane: put back one highlight"]
        wrote = 1
    elif arm == "redo a removal":
        viewer.remove_annotation(record_of(viewer, "beta"))
        P.PdfPaneUndoMarkCommand(view).run(None)
        said = said_by(view, P.PdfPaneRedoMarkCommand)
        want = ["PdfPane: removing one text"]
        wrote = 0
    elif arm == "nothing to redo":
        said = said_by(view, P.PdfPaneRedoMarkCommand)
        want = ["PdfPane: nothing to redo"]
        wrote = 0
    elif arm == "nothing to undo":
        said = said_by(view, P.PdfPaneUndoMarkCommand)
        want = ["PdfPane: nothing to undo"]
        wrote = 0
    else:
        said = said_by(view, P.PdfPaneUndoMarkCommand)
        want = ["PdfPane: nothing left to undo -- marks made before this "
                "session are part of the document; right-click one to remove "
                "it"]
        wrote = 0
    mark_elsewhere(viewer)
    ctrl_s(view)
    run_for(1500)
    notes = (["alpha"] if arm == "redo a removal" else ["alpha", "beta"]
             if arm == "nothing left to undo" else [])
    print("row 1517 (%s): said %r; notes after the save %r, highlights %d"
          % (arm, said, notes_in(path), highlights_in(path)))
    check("row 1517 (%s): the line stays true, and the save writes what it "
          "says" % arm,
          said == want and notes_in(path) == notes
          and highlights_in(path) == wrote + 1 and not viewer.pending,
          repr((said, notes_in(path), highlights_in(path))))


@row(1518, [("ctrl+y after Remove",), ("a newer line stays",)])
def _(arm):
    """Review F1, the ctrl+y path: Remove of a pending highlight drops it
    and says "took the highlight back -- it was never saved"; ctrl+y puts
    it back, says so, and takes Remove's line down -- the next save writes
    the highlight. "a newer line stays": a sync line set after Remove's is
    not Remove's, and ctrl+y leaves it up. Reverts: no clear of Remove's
    line (it stays SYNC_STATUS_MS); a clear without the generation (the
    newer line goes too)."""
    path = copy_of("redo after remove %s.pdf" % arm, SMALL)
    view, viewer = open_tab(path)
    mark(viewer)
    viewer.remove_annotation(viewer.pending[-1].annot)
    removed = view.get_status("pdfpane_sync")
    newer = "PdfPane: a newer line (planted)"
    if arm == "a newer line stays":
        viewer._set_sync_status(newer)
    said = said_by(view, P.PdfPaneRedoMarkCommand)
    sync = view.get_status("pdfpane_sync")
    ctrl_s(view)
    run_for(1500)
    print("row 1518 (%s): Remove's line %r; ctrl+y said %r, sync line then "
          "%r; highlights after the save %d"
          % (arm, removed, said, sync, highlights_in(path)))
    check("row 1518 (%s): ctrl+y after Remove of a pending mark says \"put "
          "back\", %s, and the save writes it" % (
              arm, "takes Remove's line down" if arm == "ctrl+y after Remove"
              else "leaves a newer line up"),
          removed == "PdfPane: took the highlight back -- it was never saved"
          and said == ["PdfPane: put back one highlight"]
          and sync == ("" if arm == "ctrl+y after Remove" else newer)
          and highlights_in(path) == 1 and not viewer.pending,
          repr((removed, said, sync, highlights_in(path))))

# ------------------------------- EOF: the save side (rows 9901-9912)
#
# docs/PLAN.md, "EOF": mutool refuses an incremental save onto a file it
# had to repair -- the short F15 line on the bar, mutool's sentence on the
# console, ctrl+s and Save As alike, no remedy; a save refused while the
# file does not end with %%EOF ("no eof") or cannot be read ("unread")
# names no Reload; the ask's answer reads the strict rule; Q-ACT and
# his_reload_landed read it too. On the committed fixtures of
# tests/fixtures/eof/ and real mutool. Each check names its revert.

EOF_FIX = os.path.join(REPO, "tests", "fixtures", "eof")


def _eof(name):
    return os.path.join(EOF_FIX, name)


def _sha(path):
    import hashlib
    return hashlib.sha256(read(path)).hexdigest()


def _both_streams(fn):
    """What fn printed on both streams -- Sublime's console shows both, and
    a traceback goes to stderr (still printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        fn()
    text = out.getvalue()
    sys.stdout.write(text)
    return text


def _repaired_case(row_no, label, source):
    """A file mutool had to repair, in place and through W1 (forced): the
    load line is the fact only; a mark through the real Highlight command
    is accepted (his answer 4); ctrl+s and Save As each give the short
    refusal, mutool's words on the console, nothing written anywhere.
    Reverts: the rev3 bar text (mutool's quote and a Save As remedy); Save
    As mapped to "copy failed"; the refusal named by the temp copy."""
    for route in ("inplace", "w1"):
        reset()
        path = copy_of("%s %s.pdf" % (label, route), source)
        base = os.path.basename(path)
        src_sha = _sha(path)
        if route == "w1":
            REAL.w1_applies = lambda pdf: True
        try:
            view, viewer = open_tab(path)
            annots_ready(viewer)
            warn = viewer.warning
            x, y = word_point(viewer, 1)
            held = len(viewer.pending)
            P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
            marked = wait_for(lambda: len(viewer.pending) == held + 1, 30)
            printed = console(lambda: ctrl_s(view))
            said = line(view)
            want = savenet.status_line("repaired", 1, base)
            target = os.path.join(folder(), "the copy %s %s.pdf"
                                  % (label, route))
            printed2 = _both_streams(lambda: save_as(view, target))
            said2 = line(view)
            view.buf.name = path
            check("row %d %s: the load line states the fact only"
                  % (row_no, route),
                  warn == "%s: mutool had to repair it to read it" % base,
                  warn)
            check("row %d %s: a mark through the real Highlight command is "
                  "accepted (his answer: marks allowed)" % (row_no, route),
                  marked, repr(len(viewer.pending)))
            check("row %d %s: ctrl+s -> the short refusal on the bar, "
                  "mutool's words on the console, no remedy"
                  % (row_no, route),
                  said == want and "mutool refused to write it" in said
                  and "Can't do incremental writes on a "
                  "repaired file" in printed and "Save As" not in said
                  and "Reload" not in said and unwritten(view) == 1,
                  repr((said, printed[-160:])))
            check("row %d %s: Save As -> the same refusal at the PDF, no "
                  "copy made, the mark still pending, the source untouched"
                  % (row_no, route),
                  said2 == want and not os.path.exists(target)
                  and unwritten(view) == 1 and _sha(path) == src_sha,
                  repr((said2, os.path.exists(target), unwritten(view))))
            check("row %d %s: the Save As message names the tab's file (a "
                  "copy of it), never PdfPane's temp copy -- nor does the "
                  "console's traceback, whose chained cause would (the "
                  "rig's F3); mutool's words on the console"
                  % (row_no, route),
                  ("refused to add to a copy of %s" % base) in printed2
                  and "saveas-" not in printed2
                  and "During handling of the above exception" not in printed2
                  and "Can't do incremental writes on a repaired file"
                  in printed2, repr(printed2[-300:]))
        finally:
            REAL.__dict__.pop("w1_applies", None)


@row(9901)
def _():
    # verify.pdf + 1 saved note, its startxref stale.
    _repaired_case(9901, "verify-nines", _eof("verify+note-nines.pdf"))


@row(9902)
def _():
    # A pdfunite output with 6 marks.
    _repaired_case(9902, "unite", _eof("pdfunite-verify+note.pdf"))


@row(9903)
def _():
    # The triage's 7903 turned round (defect (a)): a 3-note append cut at
    # 85 % under an open tab: WRITING, not reloaded; Reload lands with the
    # no-%%EOF + repaired line; ctrl+s gives mutool's refusal. Revert: the
    # shipped 2 KB rule (it reloads by itself).
    path = copy_of("c903.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    before = os.path.getsize(path)
    work = os.path.join(os.path.dirname(path), "other.pdf")
    shutil.copyfile(path, work)
    saved_notes(work, ["other 1", "other 2", "other 3"])
    data = read(work)
    with open(path, "wb") as fh:
        fh.write(data[:before + int((len(data) - before) * 0.85)])
    tick(viewer)
    run_for(3000)
    tick(viewer)
    run_for(1500)
    check("row 9903: a cut append is WRITING, not reloaded",
          viewer.disk[0] == "writing" and viewer.claim != V.file_state(path),
          repr(viewer.disk))
    P.PdfPaneReloadCommand(view).run(None)
    wait_for(lambda: V.for_view(view) is not None
             and V.for_view(view).claim == V.file_state(path))
    run_for(1500)
    viewer = V.for_view(view)
    check("row 9903: Reload lands with the no-%%EOF + repaired line (the "
          "facts only)", viewer.warning == "c903.pdf does not end with "
          "%%EOF, and mutool had to repair it to read it",
          repr(viewer.warning))
    mark(viewer)
    console(lambda: ctrl_s(view))
    check("row 9903: ctrl+s -> mutool's refusal",
          line(view) == savenet.status_line("repaired", 1, "c903.pdf")
          and "mutool refused to write it" in line(view), repr(line(view)))


def _leftover_over(label, leftover):
    """A marked tab whose PDF a build then left without %%EOF (E1's LuaTeX
    mid-build file, or a LuaLaTeX fatal error's leftover): WRITING."""
    path = copy_of("%s %s" % (label, leftover), SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    mark(viewer)
    shutil.copyfile(_eof(leftover), path)
    st = os.stat(path)
    os.utime(path, ns=(st.st_mtime_ns + 10 ** 9, st.st_mtime_ns + 10 ** 9))
    tick(viewer)
    run_for(1000)
    return path, view, viewer


LEFTOVERS = ("luatex-midbuild.pdf", "lualatex-fatal-leftover.pdf")


@row(9990)
def _():
    # Spec check 10: ctrl+s in WRITING advises no Reload. Revert:
    # _failed_cause without "no eof" (the shipped "changed" line).
    for leftover in LEFTOVERS:
        reset()
        path, view, viewer = _leftover_over("sc", leftover)
        console(lambda: ctrl_s(view))
        said = line(view) or ""
        check("row 9990 %s: WRITING, ctrl+s -> the no-%%%%EOF save line, no "
              "Reload advice, marks kept" % leftover,
              viewer.disk[0] == "writing"
              and said == savenet.status_line("no eof", 1,
                                              os.path.basename(path))
              and "at the last save attempt" in said
              and "Reload" not in said and unwritten(view) == 1, repr(said))


@row(9991)
def _():
    # Spec check 3 finding 1: Save As in WRITING advises no Reload, and no
    # copy is made. Revert: Save As maps "no eof" to "changed".
    for leftover in LEFTOVERS:
        reset()
        path, view, viewer = _leftover_over("sa", leftover)
        target = os.path.join(folder(), "the copy %s" % leftover)
        console(lambda: save_as(view, target))
        view.buf.name = path
        said = line(view) or ""
        check("row 9991 %s: WRITING, Save As -> the no-%%%%EOF line, no "
              "Reload, no copy, marks kept" % leftover,
              viewer.disk[0] == "writing"
              and said == savenet.status_line("no eof", 1,
                                              os.path.basename(path))
              and "at the last save attempt" in said
              and "Reload" not in said and not os.path.exists(target)
              and unwritten(view) == 1, repr(said))


@row(8804)
def _():
    # The review's F2 (class 1): ctrl+s over a build's leftover (no
    # %%EOF), then the build finishes -- a complete file -- and the tick
    # declines it: the held save line is the attempt's finding, still true
    # (master's present-tense "does not end with %%EOF" was then false).
    # Revert: the present-tense wording.
    path, view, viewer = _leftover_over("f2", "lualatex-fatal-leftover.pdf")
    console(lambda: ctrl_s(view))
    said = line(view) or ""
    shutil.copyfile(FIXTURE, path)
    st = os.stat(path)
    os.utime(path, ns=(st.st_mtime_ns + 3 * 10 ** 9,
                       st.st_mtime_ns + 3 * 10 ** 9))
    tick(viewer)
    run_for(1500)
    viewer = V.for_view(view) or viewer
    held = line(view) or ""
    check("row 8804: the 'no eof' line names the save attempt; once the "
          "build ends with a complete file it is still held, and still "
          "true", said == savenet.status_line(
              "no eof", 1, os.path.basename(path)) and held == said
          and R.ends_with_eof(path) is True
          and "at the last save attempt" in held
          and "does not end" not in held and unwritten(view) == 1,
          repr((said, held, viewer.disk[0])))


@row(9906)
def _():
    # Spec check 3 finding 7: in the stopped tier a REAL second ctrl+s
    # reaches "no eof", and the STOPPED line is held at once. Revert:
    # _resay_writing a no-op.
    path = copy_of("stop906.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    mark(viewer)
    with open(path, "ab") as fh:     # as the stopped save left it
        fh.write(b"\n12 0 obj\n<< /Type /Annot /Subtype /Highlight /Rect [")
    viewer._stopped_at = V.file_state(path)
    V.set_save_status(view, "may be damaged", os.path.basename(path))
    tick(viewer)
    run_for(500)
    before = view.get_status("pdfpane_disk")
    console(lambda: ctrl_s(view))
    run_for(200)
    check("row 9906: stopped tier; a real ctrl+s -> the no-%%EOF save line, "
          "and the STOPPED line held", not before
          and line(view) == savenet.status_line("no eof", 1, "stop906.pdf")
          and view.get_status("pdfpane_disk")
          == V.declined.writing_line(path, "stopped"),
          repr((before, line(view), view.get_status("pdfpane_disk"))))


@row(9907)
def _():
    # _verdict: a recoverable DamagedDocument opens (no "another reason"
    # line). Revert: the recoverable check removed.
    for source in (_eof("pdfunite-verify+note.pdf"),
                   _eof("verify+note-nines.pdf")):
        path = copy_of("verdict %s" % os.path.basename(source), source)
        printed = console(lambda: P._verdict(REAL, path, None))
        check("row 9907 %s: _verdict says opens, no console line"
              % os.path.basename(source),
              P._verdict(REAL, path, None) == "opens"
              and "another reason" not in printed, repr(printed[-200:]))


@row(9908)
def _():
    # Spec check 3 finding 5a: a file changed and unreadable at the save
    # gets the "unread" line -- no %%EOF claim, no Reload. Revert: the
    # shipped "changed" for None.
    path = copy_of("unread908.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    mark(viewer)
    shutil.copyfile(FIXTURE, path)
    real = V.complete_on_disk
    V.complete_on_disk = lambda p: None      # the read fails at that moment
    try:
        console(lambda: ctrl_s(view))
        said = line(view) or ""
    finally:
        V.complete_on_disk = real
    check("row 9908: unreadable at save -> the unread line, no %%EOF claim, "
          "no Reload", said == savenet.status_line("unread", 1,
                                                    "unread908.pdf")
          and "at the last save attempt" in said and "just now" not in said
          and "Reload" not in said, repr(said))


@row(9909)
def _():
    # Spec check 4 finding 3: _answered. (A) the ask's Reload answered
    # after a build began writing: decide(False) moves CHANGED -> WRITING,
    # the writing line, no reload. (B) the put-back: a tab whose claim
    # itself lacks %%EOF, the file put back to exactly the claim while the
    # ask is up: CLAIMED, no line, no reload. Revert: master's branch
    # (stays CHANGED, says the line). (C) EOF-8b: the file unreadable at
    # the answer: unreadable_line, no decide, no reload. Revert: None
    # answered as False.
    world_on()
    path, view, viewer = declined_tab("ans-a.pdf")
    calls = counting_reloads(viewer)

    def build_writes():
        data = read(path)
        with open(path, "wb") as fh:
            fh.write(data[:len(data) // 2])
        return True
    ANSWERS.append(build_writes)
    world_menu_save(view)
    check("row 9909 (A): the answer after a build began writing -> WRITING, "
          "the writing line, no reload",
          not calls and viewer.disk[0] == "writing"
          and view.get_status("pdfpane_sync")
          == V.declined.writing_line(path, "writing"),
          repr((calls, viewer.disk, view.get_status("pdfpane_sync"))))
    del ASKED[:]
    reset()
    world_on()
    path = copy_of("ans-b.pdf", _eof("outline+mark-cut30.pdf"))
    view, viewer = open_tab(path)
    mark(viewer)
    world_activate(view)
    claim, claimed = viewer.claim, read(path)
    replaced(path)
    tick(viewer)
    calls = counting_reloads(viewer)
    view.set_status("pdfpane_sync", "")

    def put_back():
        with open(path, "wb") as fh:
            fh.write(claimed)
        os.utime(path, ns=(claim[0], claim[0]))
        return True
    ANSWERS.append(put_back)
    world_menu_save(view)
    check("row 9909 (B): the put-back of a claim without %%EOF -> claimed, "
          "no line, no reload", not calls and viewer.disk[0] == "claimed"
          and not view.get_status("pdfpane_sync"),
          repr((calls, viewer.disk, view.get_status("pdfpane_sync"))))
    del ASKED[:]
    reset()
    world_on()
    path, view, viewer = declined_tab("ans-c.pdf")
    calls = counting_reloads(viewer)
    view.set_status("pdfpane_sync", "")

    def unreadable():
        os.chmod(path, 0)
        return True
    ANSWERS.append(unreadable)
    try:
        world_menu_save(view)
        state = viewer.disk[0]
    finally:
        os.chmod(path, 0o644)
    check("row 9909 (C, EOF-8b): the file unreadable at the answer -> the "
          "unreadable line, no decide, no reload",
          not calls and state == "changed"
          and view.get_status("pdfpane_sync")
          == V.declined.unreadable_line(path),
          repr((calls, state, view.get_status("pdfpane_sync"))))
    del ASKED[:]


@row(9910)
def _():
    # Spec check 4 finding 6: the refusal only when mutool refused. A file
    # mutool repairs lazily (the geometry run's REPAIRED 1) whose save of a
    # mark on page 1 works: written, nothing pending, the load line stays.
    # Revert: an up-front refusal on a repaired load.
    path = copy_of("lazy910.pdf", _eof("lazy-p3content-plus4.pdf"))
    view, viewer = open_tab(path)
    annots_ready(viewer)
    warn = viewer.warning
    mark(viewer)
    console(lambda: ctrl_s(view))
    viewer = V.for_view(view)
    check("row 9910: lazy repair -> the load line, the save writes, nothing "
          "pending, no refusal line", warn == "lazy910.pdf: mutool had to "
          "repair it to read it" and unwritten(view) == 0
          and not line(view) and viewer.warning == warn,
          repr((warn, unwritten(view), line(view))))


@row(9911)
def _():
    # EOF-7, Q-ACT: a kept tab whose file a build rewrote as the 3-note
    # append cut at 75 % (no %%EOF) does not retry at his activation; the
    # complete file does. Revert: the shipped 2 KB rule (the cut retries:
    # the previous revision's %%EOF is within its last 2 KB).
    path, heir, _ = kept_heir("qact.pdf")
    rewritten(path, read(_eof("rev2-cut75.pdf")))
    attempts = STARTS.count(heir.id())
    activate(heir)
    run_for(1000)
    cut = STARTS.count(heir.id()) == attempts and is_kept(heir)
    rewritten(path, read(_eof("rev2.pdf")))
    activate(heir)
    wait_for(lambda: loaded(heir))
    check("row 9911 (EOF-7): Q-ACT -- the cut file: no retry at the "
          "activation; the complete file: reopened",
          cut and loaded(heir), "cut=%s loaded=%s" % (cut, loaded(heir)))


@row(9912)
def _():
    # EOF-10, his_reload_landed: a buffer that begins with the PDF's bytes
    # and the file cut at 85 % of an append: not landed; the whole append:
    # landed. Revert: the shipped 2 KB rule (the cut reads as landed).
    path = copy_of("landed.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    before = os.path.getsize(path)
    work = os.path.join(os.path.dirname(path), "whole.pdf")
    shutil.copyfile(path, work)
    saved_notes(work, ["note 1", "note 2", "note 3"])
    whole = read(work)
    with open(path, "wb") as fh:
        fh.write(whole[:before + int((len(whole) - before) * 0.85)])
    view.buf.text = read(path).decode("latin-1")
    cut = viewer.his_reload_landed()
    shutil.copyfile(work, path)
    view.buf.text = read(path).decode("latin-1")
    landed = viewer.his_reload_landed()
    check("row 9912 (EOF-10): his_reload_landed -- the cut file: no; the "
          "whole append: yes", cut is False and landed is True,
          repr((cut, landed)))


# ------------------------------------- undo of an edited saved mark (F2)

# What annotation_author / annotation_edit are for the EDIT (the add is
# always written with author ""): "default" -- no author, so "keep"
# behaves as "claim" and the date moves; "keep" -- an author: an "Edited
# by" line in the text, author and date untouched (mutool 1.23.10's
# setContents moves no /M: measured 2026-11-25); "claim" -- the author
# moves to "R. Marginal" and the date moves.
EDIT_MODES = {"default": ("", "keep"), "keep": ("R. Marginal", "keep"),
              "claim": ("R. Marginal", "claim")}
TEXT_MARKS = {"note": ("Text", (100.0, 100.0, 118.0, 118.0), (1.0, 1.0, 0.0)),
              "highlight": ("Highlight", (72.0, 300.0, 200.0, 318.0),
                            V.HIGHLIGHT_COLOUR)}


@contextlib.contextmanager
def edit_mode(mode):
    settings = V.settings()
    kept = settings.get("annotation_author"), settings.get("annotation_edit")
    author, how = EDIT_MODES[mode]
    settings.set("annotation_author", author)
    settings.set("annotation_edit", how)
    try:
        yield
    finally:
        settings.set("annotation_author", kept[0] or "")
        settings.set("annotation_edit", kept[1] or "keep")


def made_with_text(viewer, view, kind, text, page=0):
    """A `kind` mark with `text` made and saved by the tab, its read landed:
    `made`'s last entry. Returns its (page, obj)."""
    subtype, rect, colour = TEXT_MARKS[kind]
    if kind == "highlight" and viewer.made:
        rect = (72.0, 340.0, 200.0, 358.0)      # beside the first
    viewer.add_pending(R.PageAnnotation(page, subtype, [rect], text, colour))
    ctrl_s(view)
    run_for(1500)
    annots_ready(viewer)
    return viewer.made[-1].page, viewer.made[-1].obj


def held(viewer, key):
    """The tab's read record of (page, obj)."""
    found = [a for a in viewer.annots_by_page.get(key[0], ())
             if a.obj == key[1]]
    if len(found) != 1:
        raise RuntimeError((key, found))
    return found[0]


def edit_saved(view, viewer, key, text, landed=True, save=None):
    """PdfPane's own edit of (page, obj) to `text`, saved (by `save`, else
    ctrl+s). The date has one-second steps: the sleep lets an edit move it.
    `landed` False: the flush's own re-read never lands (start_annots
    stubbed for the save)."""
    time.sleep(1.2)
    viewer.note_annotation(held(viewer, key), text)
    if not landed:
        viewer.start_annots = lambda: None
    try:
        (save or ctrl_s)(view)
        run_for(1500)
    finally:
        viewer.__dict__.pop("start_annots", None)
    if landed:
        annots_ready(viewer)


def another_program_edits(viewer, path, key, text, read=True):
    """Another program edits (page, obj)'s text and claims it (author
    "Other", the date moved); the tab's poll claims the file, and with
    `read` the annotations read lands."""
    time.sleep(1.2)
    rec = [a for a in REAL.annotations(path)
           if (a.page, a.obj) == tuple(key)][0]
    V.write_pending(REAL, path, None, [V.PendingMark(
        "note", rec, text, base=savenet.note_text(rec.contents))],
        "Other", "claim")
    viewer.stat()
    if read:
        read_again(viewer, path)


def in_file(path, key):
    """(page, obj)'s contents in the file, or None."""
    for a in REAL.annotations(path):
        if (a.page, a.obj) == tuple(key):
            return a.contents
    return None


def will_remove(kind):
    return ["PdfPane: %s will be removed on the next save -- ctrl+z again "
            "to keep it" % TEXT_MARKS[kind][0].lower()]


def refused(said, viewer):
    """ctrl+z refused (STALE): nothing queued, a "fit" line (master's
    hiding line or undo-line's "no longer fits ... not taken back")."""
    return (len(said) == 1 and "fit" in said[0] and not viewer.pending)


ROW1521 = ([(kind, mode, landed, "in place")
            for kind in ("note", "highlight")
            for mode in ("default", "keep", "claim")
            for landed in (True, False)]
           + [("note", "default", True, "W1"),
              ("note", "default", True, "Save As")])


@row(1521, ROW1521)
def _(kind, mode, landed, route):
    """F2 (RV9957, RV9958): a mark made this session with text, saved, its
    text then edited by PdfPane and saved; ctrl+z, then a save. ctrl+z
    says the mark will be removed, and the save removes it -- no "no longer
    fit(s) ... another program" from ctrl+z or the save. `landed`: the
    edit's own re-read landed before ctrl+z (made is checked against the
    file), or not (the queued removal is checked by the save's script).
    Routes: in place, W1 (REAL.w1_applies forced), a Save As of the edit
    (the tab then on the copy). Reverts (PLAN's undo-edit labels): R1 the
    rebase off -- every arm red; R2 `booked` not rebased -- the six
    date-moving arms whose read landed (in place: note and highlight under
    default and claim; W1; Save As) red, `unfit` being keyed by identity."""
    tag = "row 1521 (%s, %s, %s, %s)" % (
        kind, mode, "read landed" if landed else "read not landed", route)
    path = copy_of("edited made %s %s %s %s.pdf"
                   % (kind, mode, landed, route.replace(" ", "")), SMALL)
    if route == "W1":
        REAL.w1_applies = lambda pdf: True
    try:
        view, viewer = open_tab(path)
        annots_ready(viewer)
        key = made_with_text(viewer, view, kind, "t1")
        save = None
        if route == "Save As":
            target = os.path.join(os.path.dirname(path),
                                  "edited made as %s.pdf" % mode)
            save = lambda v: save_as(v, target)
        with edit_mode(mode):
            edit_saved(view, viewer, key, "t2", landed, save)
        if route == "Save As":
            path = target
        written = in_file(path, key)
        said = said_by(view, P.PdfPaneUndoMarkCommand)
        mark_elsewhere(viewer)
        printed = console(lambda: (ctrl_s(view), run_for(1500)))
        sync = view.get_status("pdfpane_sync") or ""
        after = in_file(path, key)
    finally:
        REAL.__dict__.pop("w1_applies", None)
    print("ROW1521 %s: written %r; ctrl+z %r; after the save %r; sync %r; "
          "console %r" % (tag, written, said, after, sync, printed[-300:]))
    check("%s: ctrl+z says the mark will be removed and the save removes it, "
          "no 'another program' anywhere" % tag,
          written is not None and written.startswith("t2")
          and said == will_remove(kind) and after is None
          and "not written" not in printed and "fit" not in sync,
          repr((written, said, after, sync, printed[-300:])))


@row(1522)
def _():
    """Several edits, several saves, then ctrl+z and ctrl+y: note A made,
    highlight B (a comment) made; A edited and saved twice, B once. ctrl+z
    walks `made` newest first: B will be removed, B kept, A will be
    removed, A kept; ctrl+y removes A again; the save removes A and keeps
    B with its edited comment. Reverts: R1 the rebase off (the first
    ctrl+z refused); R2 `booked` not rebased."""
    path = copy_of("edited twice.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    a = made_with_text(viewer, view, "note", "a1")
    b = made_with_text(viewer, view, "highlight", "b1")
    edit_saved(view, viewer, a, "a2")
    edit_saved(view, viewer, a, "a3")
    edit_saved(view, viewer, b, "b2")
    said = [said_by(view, P.PdfPaneUndoMarkCommand) for _ in range(4)]
    said.append(said_by(view, P.PdfPaneRedoMarkCommand))
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    sync = view.get_status("pdfpane_sync") or ""
    want = [will_remove("highlight"),
            ["PdfPane: highlight kept -- ctrl+y to remove it"],
            will_remove("note"),
            ["PdfPane: text kept -- ctrl+y to remove it"],
            ["PdfPane: removing one text"]]
    print("ROW1522: said %r; A %r B %r; sync %r; console %r"
          % (said, in_file(path, a), in_file(path, b), sync, printed[-300:]))
    check("row 1522: z z z z y after edited saves walks `made` as it is in "
          "the file; the save removes A, keeps B's edited comment",
          said == want and in_file(path, a) is None
          and in_file(path, b) == "b2" and "not written" not in printed
          and "fit" not in sync,
          repr((said, in_file(path, a), in_file(path, b), sync)))


@row(1523, [("saved edit, Remove, save",), ("saved edit, Remove, z z",),
            ("edit and Remove pending, save",)])
def _(arm):
    """An edit then Remove of a mark made this session. "saved edit,
    Remove, save": removed, no orphan, and ctrl+z then has nothing of it
    to take back (a control; its own revert would be the removal loop
    leaving `made` -- ctrl+z offers a removed mark). "saved edit, Remove,
    z z": the second ctrl+z queues the mark's removal and the save does it
    (reverts: R1 the rebase off; R2 `booked` not rebased). "edit and Remove
    pending, save": M7, the removal only; nothing left in `made`
    (control)."""
    tag = "row 1523 (%s)" % arm
    path = copy_of("edit remove %s.pdf" % arm.replace(",", ""), SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "n1")
    if arm == "edit and Remove pending, save":
        viewer.note_annotation(held(viewer, key), "n2")
    else:
        edit_saved(view, viewer, key, "n2")
    viewer.remove_annotation(held(viewer, key))
    said = []
    if arm == "saved edit, Remove, z z":
        said = [said_by(view, P.PdfPaneUndoMarkCommand) for _ in range(2)]
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    annots_ready(viewer)
    after = in_file(path, key)
    then = said_by(view, P.PdfPaneUndoMarkCommand)
    print("%s: said %r; after %r; ctrl+z then %r; made %d; console %r"
          % (tag, said, after, then, len(viewer.made), printed[-300:]))
    want = ([["PdfPane: text kept -- ctrl+y to remove it"], will_remove("note")]
            if arm == "saved edit, Remove, z z" else [])
    check("%s: the mark is removed, no orphan, `made` holds nothing of it"
          % tag,
          said == want and after is None and "not written" not in printed
          and not viewer.made and then and then[0].startswith(
              "PdfPane: nothing"),
          repr((said, after, then, len(viewer.made))))


@row(1524, [("the edit's save fails",), ("one of two edits orphaned",)])
def _(arm):
    """A save that does not write the edit rebases nothing. "the edit's
    save fails" (a planted RendererError): the edit stays pending; ctrl+z
    takes it back, ctrl+z again queues the mark's removal (it fits: the
    file was never changed), the save removes it. Revert: R6 the rebase
    taken from the pending edit before the write (`made` gets the typed text: the
    save orphans the removal). "one of two edits orphaned": made B then A;
    both edited, then another program edits B and the file is read again
    (B's edit hidden); the save writes A's edit and orphans B's. ctrl+z
    then removes A (rebased), and the next ctrl+z is refused for B (another
    program did change it). Reverts: R1 the rebase off and R2 `booked` not
    rebased (A refused); R5 `made`/`booked` re-taken from every read (B
    queued); R12 the rebase also for edits outside `done.changed` (B's
    orphaned edit rebased)."""
    tag = "row 1524 (%s)" % arm
    path = copy_of("edit refused %s.pdf" % arm, SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    if arm == "the edit's save fails":
        key = made_with_text(viewer, view, "note", "n1")
        viewer.note_annotation(held(viewer, key), "n2")
        BACKEND.write_fails = R.RendererError("planted (row 1524)")
        try:
            failed = console(lambda: (ctrl_s(view), run_for(1500)))
        finally:
            BACKEND.write_fails = None
        kept = [m.op for m in viewer.pending]
        said = [said_by(view, P.PdfPaneUndoMarkCommand) for _ in range(2)]
        printed = console(lambda: (ctrl_s(view), run_for(1500)))
        after = in_file(path, key)
        print("%s: pending after the failed save %r; said %r; after %r; "
              "console %r" % (tag, kept, said, after, printed[-300:]))
        check("%s: nothing rebased: z takes the edit back, z queues the "
              "removal, the save removes the mark" % tag,
              "planted" in failed and kept == ["note"] and said == [
                  ["PdfPane: the note is back to what is saved -- ctrl+y to "
                   "put the edit back"], will_remove("note")]
              and after is None and "not written" not in printed,
              repr((kept, said, after, printed[-300:])))
        return
    b = made_with_text(viewer, view, "note", "b1")
    a = made_with_text(viewer, view, "highlight", "a1")
    time.sleep(1.2)
    viewer.note_annotation(held(viewer, a), "a2")
    viewer.note_annotation(held(viewer, b), "b2")
    another_program_edits(viewer, path, b, "theirs")
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    annots_ready(viewer)
    first = said_by(view, P.PdfPaneUndoMarkCommand)
    console(lambda: (ctrl_s(view), run_for(1500)))
    annots_ready(viewer)
    second = said_by(view, P.PdfPaneUndoMarkCommand)
    print("%s: flush console %r; ctrl+z %r; then %r [%s]; A %r B %r"
          % (tag, printed[-300:], first, second, ops(viewer),
             in_file(path, a), in_file(path, b)))
    check("%s: A's written edit rebased (removed by ctrl+z and the save), "
          "B's orphaned edit not (its ctrl+z refused, theirs kept)" % tag,
          "not written (changed by another program)" in printed
          and first == will_remove("highlight") and refused(second, viewer)
          and in_file(path, a) is None and in_file(path, b) == "theirs",
          repr((first, second, in_file(path, a), in_file(path, b))))


@row(1525, [("theirs after ours, read",), ("theirs after ours, not read",),
            ("renumbered before ours",), ("theirs before ours",)])
def _(arm):
    """A stale record stays stale. "theirs after ours": PdfPane's edit
    saved, then another program edits the mark: with the read landed,
    ctrl+z is refused; without it, ctrl+z queues and the save orphans it
    as "changed by another program" -- both true, theirs kept. "renumbered
    before ours": the made note's number names a colleague's note (another
    program), the tab reads it, he edits that note and saves: ctrl+z is
    refused -- never a removal of the colleague's note. "theirs before
    ours": another program edits the made note, the tab reads it, he edits
    it again and saves: ctrl+z refused. Reverts: R5 `made`/`booked`
    re-taken from every read ("theirs after ours, read", both "before
    ours" red); R3 the identity-only rebase and nosame (the gate without
    `same_record`): both "before ours" red; R1 the rebase off and R2
    `booked` not rebased: "theirs after ours, not read" red (unrebased,
    ctrl+z is refused before the save can orphan it -- the arm proves it
    reached the rebased state)."""
    tag = "row 1525 (%s)" % arm
    path = copy_of("stale stays %s.pdf" % arm.replace(",", ""), SMALL)
    if arm == "renumbered before ours":
        saved_notes(path, ["took the number"], page=1, author="Colleague")
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "n1")
    printed = ""
    if arm.startswith("theirs after ours"):
        edit_saved(view, viewer, key, "n2")
        another_program_edits(viewer, path, key, "theirs",
                              read=arm.endswith(", read"))
        said = said_by(view, P.PdfPaneUndoMarkCommand)
        mark_elsewhere(viewer)
        printed = console(lambda: (ctrl_s(view), run_for(1500)))
        want_file = "theirs"
        if arm.endswith(", read"):
            ok = refused(said, viewer)
        else:
            ok = (said == will_remove("note")
                  and "not written (changed by another program)" in printed)
            viewer.pending[:] = []
    else:
        if arm == "renumbered before ours":
            other = record_of(viewer, "took the number", 1)
            move_into(path, key[1], other.obj, page=1)
            # the number now names the colleague's note -- on page 1 too?
            viewer.stat()
            read_again(viewer, path)
            target = [a for p in viewer.annots_by_page.values() for a in p
                      if a.obj == key[1]]
            want_file = "theirs2"
            time.sleep(1.2)
            viewer.note_annotation(target[0], "theirs2")
            ctrl_s(view)
            run_for(1500)
            annots_ready(viewer)
            key = (target[0].page, target[0].obj)
        else:
            another_program_edits(viewer, path, key, "theirs")
            want_file = "mine"
            edit_saved(view, viewer, key, "mine")
        said = said_by(view, P.PdfPaneUndoMarkCommand)
        mark_elsewhere(viewer)
        printed = console(lambda: (ctrl_s(view), run_for(1500)))
        ok = refused(said, viewer)
    after = in_file(path, key)
    print("%s: ctrl+z %r; the mark after the save %r; console %r"
          % (tag, said, after, printed[-300:]))
    check("%s: the stale record stays stale; the mark another program "
          "changed is kept" % tag,
          ok and after is not None and after.startswith(want_file),
          repr((said, after, printed[-300:])))


@row(1526, [("one object on two pages",), ("a panel on the serial",)])
def _(arm):
    """The same mark under two keys. "one object on two pages": the made
    note's object put in page 2's /Annots too (another program; it still
    fits), edited through page 2 and saved: the object's page-1 entry is
    rebased, ctrl+z queues its removal, the save removes it (page 2's entry
    stays: M8, declared). Revert: R4 the gate by (page, obj) instead of
    the object (ctrl+z refused). "a panel on the serial": a note panel open on
    the pending addition across its save and an edit's save resolves the
    mark, and its record is the file's (the commit's test, pdfpane.py's
    `resolve` then `same_record`). Reverts: R1 the rebase off and R2
    `booked` not rebased turn both arms red."""
    tag = "row 1526 (%s)" % arm
    path = copy_of("same mark %s.pdf" % arm, SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    if arm == "one object on two pages":
        key = made_with_text(viewer, view, "note", "n1")
        rc, out, err = REAL._run_js(DUPLICATE % {"to": 1, "obj": key[1]},
                                    path)
        if "DUPLICATED" not in out:
            raise RuntimeError((out, err))
        viewer.stat()
        read_again(viewer, path)
        edit_saved(view, viewer, (1, key[1]), "n2")
        read_again(viewer, path)            # the edit's read, landed for sure
        said = said_by(view, P.PdfPaneUndoMarkCommand)
        printed = console(lambda: (ctrl_s(view), run_for(1500)))
        print("%s: ctrl+z %r; page 1 %r page 2 %r; console %r"
              % (tag, said, in_file(path, key), in_file(path, (1, key[1])),
                 printed[-300:]))
        check("%s: ctrl+z queues the page-1 entry's removal, the save does "
              "it, no orphan" % tag,
              said == will_remove("note") and in_file(path, key) is None
              and "not written" not in printed,
              repr((said, in_file(path, key), printed[-300:])))
        return
    subtype, rect, colour = TEXT_MARKS["note"]
    annot = R.PageAnnotation(0, subtype, [rect], "n1", colour)
    viewer.add_pending(annot)
    panel = V.NotePanel(V.identity(annot), None, None)
    viewer.open_panels[-1526] = panel
    try:
        ctrl_s(view)
        run_for(1500)
        annots_ready(viewer)
        key = (viewer.made[-1].page, viewer.made[-1].obj)
        edit_saved(view, viewer, key, "n2")
        found = viewer.resolve(panel.key)
        same = found is not None and V.same_record(panel.record, found)
    finally:
        viewer.open_panels.pop(-1526, None)
    print("%s: resolved %r; panel record %r; same %r"
          % (tag, found and (found.obj, found.record, found.contents),
             panel.record and panel.record.record, same))
    check("%s: the panel's serial resolves the edited mark, its record the "
          "file's" % tag,
          same and found.contents == "n2" and panel.contents == "n2",
          repr((found, panel.record)))


# Another program's write between our SAVED and the walk's re-open (attack U1).
GAP_JS = """(function () {
	var d2 = Document.openDocument(scriptArgs[0]);
	if (d2.needsPassword()) d2.authenticatePassword(pw);
	var pg = d2.loadPage(%(page)d);
	var an = pg.getAnnotations();
	for (var j = 0; j < an.length; j++) {
		var o = an[j].getObject();
		if (o.isIndirect() && o.asIndirect() === %(obj)d) {
			an[j].setContents("theirs in the gap");
			an[j].setAuthor("Other");
			an[j].update();
		}
	}
	d2.getTrailer().delete("XRefStm");
	d2.save(scriptArgs[0], "incremental");
})();"""


@contextlib.contextmanager
def nothing_read_back():
    """The edit's run cut in the walk after SAVED (FLUSH_TIMEOUT 1.5 s) and
    R-B's re-read run past FLUSH_GRACE: nothing of the object read back."""
    kept_records_js = R._RECORDS_JS
    R._RECORDS_JS = R._RECORDS_JS.replace("/*SPIN walk*/", _spin(4000), 1)
    try:
        with slow_save(timeout=1.5, grace=2.0, walk=4000):
            yield
    finally:
        R._RECORDS_JS = kept_records_js


def never_confirmed_line(path):
    """ctrl+z's refusal of a `made` entry in `unconfirmed` (undo-edit F4's
    wording, true in every state it is reached in)."""
    return ["PdfPane: a save of that mark in %s was never confirmed -- not "
            "taken back" % os.path.basename(path)]


def took_back_unsure_line(path):
    return ["PdfPane: took back that change -- PdfPane cannot tell whether "
            "%s already has it" % os.path.basename(path)]


def unsure_redo_line(path):
    return ["PdfPane: that change no longer fits %s as it reads now (PdfPane "
            "cannot tell whether its last save wrote it) -- not put back"
            % os.path.basename(path)]


@row(1527, [("default", "never read back"), ("keep", "never read back"),
            ("keep", "then an edit read back"),
            ("default", "then an edit read back"),
            ("default", "an equal twin"),
            ("default", "report cut, re-read succeeds")])
def _(mode, case):
    """U1-2 and its neighbours: PdfPane's edit of a made note is written
    (CHANGED, SAVED) and its report cut in the walk. "never read back": R-B's
    re-read runs out of time too -- ctrl+z is refused with "a save of that
    mark in X was never confirmed", never "(it was changed by another
    program)", nothing queued, the note kept (reverts: R8 no `unconfirmed`
    -- default: the "another program" refusal; keep: a removal the save
    orphans; R1 the rebase off; R3 the identity-only rebase). "then an edit
    read back", keep: a later edit of the note, read back, confirms it --
    ctrl+z queues its removal, the save removes it (reverts: R10
    `unconfirmed` not cleared by a confirmed rebase; R1). The same under
    default: the unconfirmed save moved the date, so the held record is not
    the later edit's base and stays unconfirmed -- ctrl+z refused with the
    same line, true (PdfPane cannot tell whether that move was its own),
    the note kept (review finding 4; revert: R8, the "another program"
    refusal). "an equal twin": two notes of equal
    records written in one save, A edited and never read back -- B
    (untouched) is not unconfirmed, ctrl+z queues B's removal, the save
    removes B (revert: noobj, the gate without the object number). "report
    cut, re-read succeeds": R-B's re-read gives the record -- the rebase
    holds, ctrl+z queues, the save removes it (reverts: R1 the rebase off;
    R2 `booked` not rebased)."""
    tag = "row 1527 (%s, %s)" % (mode, case)
    path = copy_of("unread edit %s %s.pdf" % (mode, case.replace(",", "")),
                   SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    if case == "an equal twin":
        subtype, rect, colour = TEXT_MARKS["note"]
        viewer.add_pending(R.PageAnnotation(0, subtype, [rect], "a1", colour))
        viewer.add_pending(R.PageAnnotation(0, subtype, [rect], "b1", colour))
        ctrl_s(view)
        run_for(1500)
        annots_ready(viewer)
        key = (viewer.made[0].page, viewer.made[0].obj)
        twin = (viewer.made[1].page, viewer.made[1].obj)
        equal = V.same_record(viewer.made[0], viewer.made[1])
    else:
        key = made_with_text(viewer, view, "note", "t1")
        twin, equal = None, True
    time.sleep(1.2)
    with edit_mode(mode):
        viewer.note_annotation(held(viewer, key), "t2")
        if case == "report cut, re-read succeeds":
            with slow_save(timeout=1.5, grace=2.0, walk=4000):
                first = console(lambda: (ctrl_s(view), run_for(1500)))
        else:
            with nothing_read_back():
                first = console(lambda: (ctrl_s(view), run_for(1500)))
        run_for(1500)
        annots_ready(viewer)
        if case == "then an edit read back":
            edit_saved(view, viewer, key, "t3")
    said = said_by(view, P.PdfPaneUndoMarkCommand)
    queued = ops(viewer)
    mark_elsewhere(viewer)
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    after = in_file(path, key)
    print("%s: first save %r; ctrl+z %r; queued %r; after %r; twin %r "
          "(equal %r); console %r"
          % (tag, first[-200:], said, queued, after,
             twin and in_file(path, twin), equal, printed[-300:]))
    if case == "never read back":
        ok = ("could not be read back" in first
              and said == never_confirmed_line(path)
              and not any(op == "remove" for op, _o, _t, _s in queued)
              and after is not None and after.startswith("t2")
              and "not written" not in printed)
    elif case == "then an edit read back" and mode != "keep":
        ok = (said == never_confirmed_line(path)
              and not any(op == "remove" for op, _o, _t, _s in queued)
              and after is not None and after.startswith("t3")
              and "not written" not in printed)
    elif case == "an equal twin":
        ok = (equal and "could not be read back" in first
              and said == will_remove("note") and in_file(path, twin) is None
              and after is not None and after.startswith("t2")
              and "not written" not in printed)
    else:
        ok = (said == will_remove("note") and after is None
              and "not written" not in printed)
    check("%s: ctrl+z says only what PdfPane observed, and the save does "
          "what it says" % tag, ok,
          repr((said, queued, after, twin and in_file(path, twin),
                printed[-300:])))


@row(1528)
def _():
    """U1-1: between PdfPane's SAVED and the run's own re-open, another
    program writes the edited note (text "theirs in the gap", author
    "Other"): the read-back is theirs, not the text PdfPane wrote, so
    `made` is not rebased -- ctrl+z is refused "(it was changed by another
    program)" (true) and the save keeps their note. Revert: the rebase
    without the text test, R7 (ctrl+z queues, the save removes their
    note); also R5 `made`/`booked` re-taken from every read and R3 the
    identity-only rebase."""
    tag = "row 1528"
    path = copy_of("gap write.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "t1")
    time.sleep(1.2)
    viewer.note_annotation(held(viewer, key), "mine")
    with slow_save(timeout=60, grace=60,
                   saved=GAP_JS % {"page": key[0], "obj": key[1]}):
        first = console(lambda: (ctrl_s(view), run_for(1500)))
    annots_ready(viewer)
    said = said_by(view, P.PdfPaneUndoMarkCommand)
    mark_elsewhere(viewer)
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    after = in_file(path, key)
    print("%s: ctrl+z %r; after the save %r; console %r"
          % (tag, said, after, printed[-300:]))
    check("%s: a write in the gap is another program's: refused, theirs "
          "kept" % tag,
          refused(said, viewer) and "another program" in said[0]
          and after == "theirs in the gap",
          repr((said, after, printed[-300:])))


# Another program moves an annotation object from page 1's /Annots to
# page 2's (speccheck probe 1599).
MOVE_PAGE = R._OPEN_JS + r"""
var p0 = doc.findPage(0), p1 = doc.findPage(%(to)d);
var a0 = p0.get("Annots"), ref = null, at = -1;
for (var i = 0; i < a0.length; i++)
	if (a0.get(i).isIndirect() && a0.get(i).asIndirect() === %(obj)d) { ref = a0.get(i); at = i; }
var a1 = p1.get("Annots");
if (!a1 || !a1.isArray()) { a1 = doc.newArray(); a1.push(ref); p1.put("Annots", a1); }
else { a1.push(ref); }
a0.delete(at);
saveIncremental();
print("MOVEDPAGE");
"""


@row(1529)
def _():
    """F2 (spec check): another program moves the made note's object to
    page 2's /Annots; the tab reads it (ctrl+z refused, "another program":
    true); he edits it on page 2 and saves -- read back on page 2. ctrl+z is
    still the true "(it was changed by another program)" refusal, never
    "cannot tell": the object WAS read back. Revert: R9 `unconfirmed`
    taken when the entry's own page has no read-back record."""
    path = copy_of("moved page.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "n1")
    rc, out, err = REAL._run_js(MOVE_PAGE % {"to": 1, "obj": key[1]}, path)
    if "MOVEDPAGE" not in out:
        raise RuntimeError((out, err))
    viewer.stat()
    read_again(viewer, path)
    before = said_by(view, P.PdfPaneUndoMarkCommand)
    edit_saved(view, viewer, (1, key[1]), "n2")
    read_again(viewer, path)
    said = said_by(view, P.PdfPaneUndoMarkCommand)
    print("row 1529: before the edit %r; after it %r; file p2 %r"
          % (before, said, in_file(path, (1, key[1]))))
    check("row 1529: an object read back on another page is not 'cannot "
          "tell'; the refusal stays the true 'another program'",
          refused(before, viewer) and "another program" in before[0]
          and refused(said, viewer) and "another program" in said[0]
          and in_file(path, (1, key[1])) == "n2",
          repr((before, said)))


@row(1530)
def _():
    """F4 (spec check 1597): the edit's in-place save times out after the
    append with SAVED lost ("cannot tell"); he Reloads, as its line says.
    ctrl+z takes the pending edit back saying PdfPane cannot tell whether
    the file already has it (never "the note is back to what is saved"),
    and the next ctrl+z is refused with "a save of that mark in X was never
    confirmed" (never "(it was changed by another program)").
    Revert: R11 a "cannot tell" save marks nothing unconfirmed."""
    path = copy_of("cannot tell reload.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "t1")
    time.sleep(1.2)
    viewer.note_annotation(held(viewer, key), "t2")
    with slow_save(timeout=1.5, grace=2.0, saved=6000):
        first = console(lambda: (ctrl_s(view), run_for(1500)))
    run_for(1500)
    annots_ready(viewer)
    reload_tab(view)
    run_for(3000)
    viewer = V.for_view(view)
    annots_ready(viewer)
    said = [said_by(view, P.PdfPaneUndoMarkCommand) for _ in range(2)]
    print("row 1530: first %r; file %r; ctrl+z x2 %r"
          % (first[-250:], in_file(path, key), said))
    check("row 1530: after 'cannot tell' and a Reload, ctrl+z claims nothing "
          "PdfPane did not observe",
          "cannot tell" in first and said == [
              took_back_unsure_line(path), never_confirmed_line(path)],
          repr(said))


def plugin_reloaded(view):
    """A plugin reload of the tab, as the unload and the next generation
    do it: the real carry_out (through JSON, as plain data), the Viewer
    closed, the carry handed in, the real attach -- take_carry and the
    carried start. The new Viewer."""
    import json
    carry = json.loads(json.dumps(V._require_plain(
        V.carry_out()[view.id()], "carry")))
    old = V.VIEWERS.get(view.id())
    old.close()
    V.VIEWERS.pop(view.id(), None)
    V._carried[view.id()] = carry
    viewer = V.attach(view)
    if viewer is None or not wait_for(lambda: viewer.layout is not None):
        raise RuntimeError("plugin reload: no Viewer laid out")
    run_for(1500)
    return viewer


@row(1531, [("never read back",), ("cannot tell",)])
def _(arm):
    """`unconfirmed` crosses a plugin reload (the hand-over, `_CARRY` and
    `take_carry`). "never read back": 1527's U1-2 state (default), then a
    plugin reload: ctrl+z is still refused with "a save of that mark in X
    was never confirmed", never "(it was changed by another program)".
    "cannot tell": 1530's state (a "cannot tell" save, Reload), then a
    plugin reload: z takes the pending edit back with "cannot tell whether
    X already has it" (its `unsure` crosses in the pending mirror), z is
    refused with the "never confirmed" line. Reverts: nocarry, the
    "unconfirmed" carry entry dropped (the new Viewer's set empty: the
    "another program" refusal -- both arms); R1, R3, R8: "never read
    back"."""
    tag = "row 1531 (%s)" % arm
    path = copy_of("carried unconfirmed %s.pdf" % arm, SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "t1")
    time.sleep(1.2)
    viewer.note_annotation(held(viewer, key), "t2")
    if arm == "never read back":
        with nothing_read_back():
            first = console(lambda: (ctrl_s(view), run_for(1500)))
        run_for(1500)
        annots_ready(viewer)
    else:
        with slow_save(timeout=1.5, grace=2.0, saved=6000):
            first = console(lambda: (ctrl_s(view), run_for(1500)))
        run_for(1500)
        annots_ready(viewer)
        reload_tab(view)
        run_for(3000)
        viewer = V.for_view(view)
        annots_ready(viewer)
    held_before = sorted(viewer.unconfirmed)
    viewer = plugin_reloaded(view)
    annots_ready(viewer)
    carried = sorted(viewer.unconfirmed)
    if arm == "never read back":
        said = [said_by(view, P.PdfPaneUndoMarkCommand)]
        want = [never_confirmed_line(path)]
        seen = "could not be read back" in first
    else:
        said = [said_by(view, P.PdfPaneUndoMarkCommand) for _ in range(2)]
        want = [took_back_unsure_line(path), never_confirmed_line(path)]
        seen = "cannot tell" in first
    print("%s: first %r; unconfirmed before %r, after the reload %r; "
          "ctrl+z %r" % (tag, first[-200:], held_before, carried, said))
    check("%s: after a plugin reload ctrl+z still claims nothing PdfPane "
          "did not observe" % tag,
          seen and held_before and carried == held_before and said == want,
          repr((held_before, carried, said)))


def cannot_tell_save(view, viewer, key, text, reload=True, after_run=None):
    """Edit (page, obj) to `text`; its in-place save times out after the
    append with SAVED lost ("cannot tell"; with `after_run` cutting
    PdfPane's own append, "may be damaged"); with `reload`, Reload. The
    Viewer, and the save's console."""
    time.sleep(1.2)
    viewer.note_annotation(held(viewer, key), text)
    with slow_save(timeout=1.5, grace=2.0, saved=6000, after_run=after_run):
        first = console(lambda: (ctrl_s(view), run_for(1500)))
    run_for(1500)
    annots_ready(viewer)
    if reload:
        reload_tab(view)
        run_for(3000)
        viewer = V.for_view(view)
        annots_ready(viewer)
    return viewer, first


def pre_session_note(path, text):
    """A note in the file before the tab opens (author "", PdfPane's own
    script, as another session would write it): its (page, obj)."""
    V.write_pending(REAL, path, None, [V.PendingMark(
        "add", R.PageAnnotation(0, "Text", [(100.0, 100.0, 118.0, 118.0)],
                                text, (1.0, 1.0, 0.0)))], "", "keep")
    recs = [a for a in REAL.annotations(path) if a.kind == "Text"]
    return recs[-1].page, recs[-1].obj


@row(1532, [("made",), ("pre-session",)])
def _(arm):
    """Review RV9961: a "cannot tell" save of an edit, Reload, the context
    menu's Discard (the save line's own advice), then a NEW edit of the
    same note, and ctrl+z. That edit was never sent: "the note is back to
    what is saved" -- never "PdfPane cannot tell whether X already has it".
    Both a note made this session and one from before it. Revert: fix 1
    off (the take-back line keyed by the mark's identity in `unconfirmed`,
    the op's identity put there)."""
    tag = "row 1532 (%s)" % arm
    path = copy_of("discard then edit %s.pdf" % arm, SMALL)
    if arm == "pre-session":
        key = pre_session_note(path, "t1")
        view, viewer = open_tab(path)
        annots_ready(viewer)
    else:
        view, viewer = open_tab(path)
        annots_ready(viewer)
        key = made_with_text(viewer, view, "note", "t1")
    viewer, first = cannot_tell_save(view, viewer, key, "t2")
    P.PdfPaneDropPendingCommand(view).run(None)
    run_for(500)
    viewer.note_annotation(held(viewer, key), "t3")
    said = said_by(view, P.PdfPaneUndoMarkCommand)
    print("%s: first %r; ctrl+z on the new edit %r"
          % (tag, first[-160:], said))
    check("%s: ctrl+z of an edit never sent claims no doubt about the file"
          % tag, "cannot tell" in first and said == [
              "PdfPane: the note is back to what is saved -- ctrl+y to put "
              "the edit back"], repr(said))


@row(1533, [("default",), ("keep",)])
def _(mode):
    """Review RV9963's y: 1530's "cannot tell" save, Reload; ctrl+z takes
    the pending edit back ("cannot tell whether X already has it"); ctrl+y
    is refused -- the op no longer fits the file PdfPane's own timed-out
    save may have written -- with "PdfPane cannot tell whether its last
    save wrote it", never "(it was changed by another program)"; ctrl+z is
    refused with "never confirmed". Revert: fix 2 off (ctrl+y's "another
    program" refusal)."""
    tag = "row 1533 (%s)" % mode
    path = copy_of("cannot tell redo %s.pdf" % mode, SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "t1")
    with edit_mode(mode):
        viewer, first = cannot_tell_save(view, viewer, key, "t2")
        said = [said_by(view, P.PdfPaneUndoMarkCommand),
                said_by(view, P.PdfPaneRedoMarkCommand),
                said_by(view, P.PdfPaneUndoMarkCommand)]
    print("%s: first %r; file %r; z y z %r"
          % (tag, first[-160:], in_file(path, key), said))
    check("%s: after 'cannot tell' and a Reload, z y z claim nothing "
          "PdfPane did not observe" % tag,
          "cannot tell" in first and said == [
              took_back_unsure_line(path), unsure_redo_line(path),
              never_confirmed_line(path)], repr(said))


def cut_own_append(sizes):
    """after_run: PdfPane's own append cut just before its final %%EOF (the
    kill mid-write, review RV9964 "eof"): mutool still reads the edit."""
    def cut(target):
        with open(target, "rb") as fh:
            data = fh.read()
        with open(target, "r+b") as fh:
            fh.truncate(data.rindex(b"%%EOF"))
        sizes.append(os.path.getsize(target))
    return cut


@row(1534)
def _():
    """Review RV9964 "reload, eof": the edit's in-place save is held after
    its append with SAVED lost, and its own append is cut just before the
    final %%EOF ("may be damaged"); mutool still reads the edit ("t2"), and
    he Reloads. ctrl+z takes the pending edit back with "cannot tell
    whether X already has it" (never "the note is back to what is saved",
    false: the tab shows t2), ctrl+y is refused with "PdfPane cannot tell
    whether its last save wrote it", ctrl+z with "never confirmed" (never
    "(it was changed by another program)"). Revert: fix 3 off (a "may be
    damaged" save marks nothing)."""
    tag = "row 1534"
    path = copy_of("may be damaged reload.pdf", SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    key = made_with_text(viewer, view, "note", "t1")
    sizes = []
    viewer, first = cannot_tell_save(view, viewer, key, "t2",
                                     after_run=cut_own_append(sizes))
    reads = in_file(path, key)
    said = [said_by(view, P.PdfPaneUndoMarkCommand),
            said_by(view, P.PdfPaneRedoMarkCommand),
            said_by(view, P.PdfPaneUndoMarkCommand)]
    print("%s: cut to %r; first %r; mutool reads %r; z y z %r"
          % (tag, sizes, first[-160:], reads, said))
    check("%s: after 'may be damaged' and a Reload, z y z claim nothing "
          "PdfPane did not observe" % tag,
          "may be damaged" in first and reads == "t2" and said == [
              took_back_unsure_line(path), unsure_redo_line(path),
              never_confirmed_line(path)], repr((reads, said)))


UNSURE_ORPHAN = ("PdfPane: not written (PdfPane's own earlier save may "
                 "have changed it): ")
OTHER_ORPHAN = "PdfPane: not written (changed by another program): "


def orphan_bar(n, path, cause):
    """The save's line for `n` orphaned ops: `cause` "unsure" (each sent by
    a save that cannot tell, and PdfPane's own write explains it), "other"
    (another program), "mixed"."""
    name = os.path.basename(path)
    if cause == "unsure":
        return ("PdfPane: %d of your change(s) no longer fit %s (PdfPane's "
                "own earlier save may have changed it) -- they were not "
                "written; the console lists them" % (n, name))
    if cause == "mixed":
        return ("PdfPane: %d of your change(s) no longer fit %s -- they were "
                "not written; the console lists them and why" % (n, name))
    return ("PdfPane: %d of your change(s) no longer fit %s (it was changed "
            "by another program) -- they were not written; the console lists "
            "them" % (n, name))


def orphan_said(printed, text):
    """The console's orphan lines that carry `text` as his text."""
    import json
    return [line for line in printed.splitlines()
            if line.startswith("PdfPane: not written")
            and line.endswith("-- your text: %s" % json.dumps(text))]


@row(1535, [("cannot tell",), ("cannot tell, keep",), ("may be damaged",),
            ("mixed",), ("amended",), ("unsure, then gone",)])
def _(arm):
    """An orphan of PdfPane's own earlier write (PLAN "ctrl+z of a mark
    PdfPane made and then edited", its open item; throwaway probe 1596,
    review RV9964 "reload, eof"). "cannot tell": the edit's in-place save
    times out after its append with SAVED lost, the append landed ("t2" in
    the file); he Reloads and saves again WITHOUT the advised Discard: the
    resent edit is orphaned -- its console line and the tab's line say
    PdfPane's own earlier save may have changed it, never "(changed by
    another program)". Under the default the edit moved the date (the
    script's "another"); "cannot tell, keep" ("keep" with an author) moved
    only the text, an "Edited by" line in it (the script's "edited").
    "may be damaged": the same with the append cut just
    before its final %%EOF (mutool still reads "t2"). "mixed": a
    highlight's edit sent by a save that cannot tell, then a note's edit
    another program overwrites: each console line says its own cause, the
    tab's line names none and points to the console. "amended" (the
    orphan-unsure review's F1, RV 7707): the unsure edit amended to "t3"
    before the Reload -- no save sent "t3", so the line claims no doubt
    about whether a save wrote it. "unsure, then gone" (F2, RV 7702):
    after the "cannot tell" save another program's file has no such note
    -- PdfPane's own edit never removes a mark, so the lines say "another
    program". What is written and orphaned is unchanged: the file keeps
    "t2" (and theirs). Reverts: the `unsure` check off in the orphan's
    cause (every arm but "unsure, then gone" red); the mix said as all
    unsure (`elif unsure:`; "mixed" red); the old wording ("cannot tell
    whether an earlier save already wrote it"; "amended" red, every unsure
    arm with it); OWN_WRITE_LEAVES' `why` test off ("unsure, then gone"
    red); "edited" dropped from its "note" entry ("cannot tell, keep"
    red)."""
    mode = "keep" if arm.endswith(", keep") else "default"
    with edit_mode(mode):
        orphan_of_own_write(arm)


def orphan_of_own_write(arm):
    """Row 1535's arm `arm`, under the edit mode its caller set."""
    tag = "row 1535 (%s)" % arm
    path = copy_of("orphan unsure %s.pdf" % arm.replace(" ", "")
                   .replace(",", ""), SMALL)
    view, viewer = open_tab(path)
    annots_ready(viewer)
    other = None
    if arm == "mixed":
        other = made_with_text(viewer, view, "note", "b1")
        key = made_with_text(viewer, view, "highlight", "t1")
    else:
        key = made_with_text(viewer, view, "note", "t1")
    sizes = []
    viewer, first = cannot_tell_save(
        view, viewer, key, "t2", after_run=cut_own_append(sizes)
        if arm == "may be damaged" else None,
        reload=arm not in ("amended", "unsure, then gone"))
    landed = in_file(path, key)
    text = "t2"
    if arm == "amended":
        text = "t3"
        viewer.note_annotation(held(viewer, key), text)
        reload_tab(view)
        run_for(3000)
        viewer = V.for_view(view)
        annots_ready(viewer)
    if arm == "unsure, then gone":
        # Another program's file: page 1 of the fixture, the note not in it.
        one = os.path.join(os.path.dirname(path), "orphan gone one.pdf")
        R.subprocess.run(["mutool", "merge", "-o", one, SMALL, "1"],
                         capture_output=True, timeout=120)
        replace_pdf(path, one)
        reload_now([viewer], 1)
        annots_ready(viewer)
    if other is not None:
        time.sleep(1.2)
        viewer.note_annotation(held(viewer, other), "b2")
        another_program_edits(viewer, path, other, "theirs")
    before = [(m.op, m.annot.obj, m.text, m.stale, m.unsure)
              for m in viewer.pending]
    mark_elsewhere(viewer)
    printed = console(lambda: (ctrl_s(view), run_for(1500)))
    annots_ready(viewer)
    sync = view.get_status("pdfpane_sync")
    mine, theirs = orphan_said(printed, text), orphan_said(printed, "b2")
    after = in_file(path, key), other and in_file(path, other)
    print("%s: first %r; the file before %r; ops before %r; console %r; "
          "sync %r; the file after %r"
          % (tag, first[-160:], landed, before, printed[-400:], sync, after))
    seen = "may be damaged" if arm == "may be damaged" else "cannot tell"
    sent_unsure = any(op[2] == text and op[4] for op in before)
    # "keep" with an author writes "t2" and an "Edited by" line under it.
    landed = landed and landed.split("\n")[0]
    after = (after[0] and after[0].split("\n")[0], after[1])
    if arm == "unsure, then gone":
        lines_true = (len(mine) == 1 and mine[0].startswith(OTHER_ORPHAN)
                      and sync == orphan_bar(1, path, "other"))
        want_after = (None, None)
    else:
        lines_true = (len(mine) == 1 and mine[0].startswith(UNSURE_ORPHAN)
                      and "another program" not in mine[0]
                      and "cannot tell" not in mine[0])
        want_after = ("t2", other and "theirs")
    if arm == "mixed":
        lines_true = (lines_true and len(theirs) == 1
                      and theirs[0].startswith(OTHER_ORPHAN)
                      and sync == orphan_bar(2, path, "mixed"))
    elif arm != "unsure, then gone":
        lines_true = lines_true and sync == orphan_bar(1, path, "unsure")
    check("%s: each orphan's lines say its true cause -- PdfPane's own "
          "earlier save, or another program; nothing else changes" % tag,
          seen in first and landed == "t2" and sent_unsure and lines_true
          and after == want_after
          and printed.count("PdfPane: not written") == (2 if other else 1),
          repr((landed, before, mine, theirs, sync, after)))


# ------------------------------- the note edit's raw write (raw-edit design)
# Rows 1560-1562 (docs/PLAN.md "The note edit: a raw write"): what
# PdfPane's edit of a note writes into another program's mark, on generated
# fixtures, on mutool 1.23.10 through the tab and on mutool.exe 1.28.5
# through write_pending (the tab's own Python side minus the tab). The
# 1.28.5 arms run the exe named by PDFPANE_MUTOOL_WIN; unset, each prints
# NOT RUN, never a PASS, and RESULT lists them.

NOT_RUN = []


def win_mupdf():
    """The 1.28.5 backend, or None when PDFPANE_MUTOOL_WIN is unset: of
    the generation the rows run on."""
    exe = os.environ.get("PDFPANE_MUTOOL_WIN")
    if not exe:
        return None

    class WinMuPdf(R.MuPdfBackend):
        """mutool.exe through interop: only path() differs (a Windows
        path)."""

        def path(self, p):
            return R.subprocess.check_output(["wslpath", "-w", str(p)],
                                             text=True).strip()
    return WinMuPdf({"mutool": R.ToolSpec("mutool", [exe], "native",
                                          "1.28.5")})


def not_run(tag):
    print("%s: NOT RUN (no mutool 1.28.5)" % tag)
    NOT_RUN.append(tag)


class GeneratedPdf:
    """A generated PDF: annotation objects numbered from 10, each page's
    /Annots, Helvetica at 5 and a /Multiply ExtGState at 7."""

    PAGES = (3, 4, 8)

    def __init__(self, pages):
        self.objs, self.annots, self.next = {}, [[] for _ in range(pages)], 10

    def new(self, body=b""):
        number = self.next
        self.next += 1
        self.objs[number] = body
        return number

    def form(self, w, h, content):
        content = content.encode("latin-1")
        extra = b" /ExtGState << /GS0 7 0 R >>" if b"/GS0" in content else b""
        return self.new(b"<< /Type /XObject /Subtype /Form /BBox [0 0 %g %g] "
                        b"/Resources << /Font << /Helv 5 0 R >>%s >> "
                        b"/Length %d >>\nstream\n%s\nendstream"
                        % (w, h, extra, len(content), content))

    def popup(self, parent, rect, extra=b""):
        return self.new(b"<< /Type /Annot /Subtype /Popup /Rect [%g %g %g %g] "
                        b"/Parent %d 0 R /Open false /F 28 %s >>"
                        % (tuple(rect) + (parent, extra)))

    def put(self, page, number, body, popup=None):
        self.objs[number] = body
        self.annots[page].append(number)
        if popup is not None:
            self.annots[page].append(popup)

    def write(self, path, rotate=()):
        objs = dict(self.objs)
        kids = self.PAGES[:len(self.annots)]
        objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objs[2] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
            b" ".join(b"%d 0 R" % k for k in kids), len(kids))
        objs[5] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                   b"/Encoding /WinAnsiEncoding >>")
        body = b"BT /Helv 10 Tf 20 20 Td (raw-edit fixture) Tj ET"
        objs[6] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(body),
                                                               body)
        objs[7] = b"<< /Type /ExtGState /BM /Multiply >>"
        for index, kid in enumerate(kids):
            objs[kid] = (
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                b"/Rotate %d /Resources << /Font << /Helv 5 0 R >> >> "
                b"/Contents 6 0 R /Annots [%s] >>"
                % (90 if index in rotate else 0,
                   b" ".join(b"%d 0 R" % a for a in self.annots[index])))
        size = max(objs) + 1
        out = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"
        offsets = {}
        for number in range(1, size):
            if number in objs:
                offsets[number] = len(out)
                out += b"%d 0 obj\n%s\nendobj\n" % (number, objs[number])
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % size
        for number in range(1, size):
            out += (b"%010d 00000 n \n" % offsets[number] if number in offsets
                    else b"0000000000 65535 f \n")
        out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n"
                b"%%%%EOF\n" % (size, xref))
        with open(path, "wb") as fh:
            fh.write(out)
        return path


# The marks of foreign_pdf's pages, as Acrobat and Preview write them:
# (kind, rect, extra keys, own /AP's content, contents, /RC, popup).
FOREIGN_MARKS = [
    ("Text", [300, 500, 320, 520], "/C [1 1 0] /Name /Comment",
     "1 1 0 rg 0 0 0 RG 0.5 w 0.25 0.25 19.5 19.5 re B 0 g 4 12 m 16 12 l S "
     "4 8 m 16 8 l S", "sticky", True, "plain"),
    ("Text", [100, 400, 140, 460], "/C [0 0 1] /Name /Note",
     "0 0 1 rg 0 0 40 60 re f 1 g 5 30 30 20 re f", "tall sticky", False,
     None),
    ("Highlight", [50, 700, 300, 720],
     "/QuadPoints [60 715 290 715 60 702 290 702] /C [1 1 0] /CA 1",
     "/GS0 gs 1 1 0 rg 10 2 230 13 re f", "hl comment", True, "contents"),
    ("Square", [350, 100, 450, 200], "/C [1 0 0] /BS << /W 1 /S /S >>",
     "1 0 0 RG 1 w 0.5 0.5 99 99 re S", "square", False, None),
    ("Square", [100, 100, 200, 200],
     "/C [0 0.5 0] /BS << /W 3 /S /S >> /IC [0.8 1 0.8]",
     "0 0.5 0 RG 0.8 1 0.8 rg 3 w 1.5 1.5 97 97 re B", "thick square", False,
     None),
    ("Circle", [400, 300, 500, 400], "/C [0 0 1] /BS << /W 1 >>",
     "0 0 1 RG 1 w 50 99.5 m 77 99.5 99.5 77 99.5 50 c 99.5 23 77 0.5 50 0.5 "
     "c 23 0.5 0.5 23 0.5 50 c 0.5 77 23 99.5 50 99.5 c S", "circle", False,
     None),
    ("Stamp", [220, 230, 380, 280], "/Name /Approved",
     "0 0.6 0 RG 3 w 2 2 156 46 re S BT 0 0.6 0 rg /Helv 24 Tf 12 15 Td "
     "(APPROVED) Tj ET", "stamp", False, None),
    ("Ink", [60, 250, 200, 380],
     "/InkList [[70 260 120 360 190 270]] /C [1 0 1] /BS << /W 2 >>",
     "1 0 1 RG 2 w 10 10 m 60 110 l 130 20 l S", "ink", False, None),
    ("FreeText", [300, 600, 520, 650],
     "/DA (/Helv 14 Tf 0 0 1 rg) /DS (font: Helvetica 14pt; color:#0000FF)",
     "1 1 0.8 rg 0 0 220 50 re f BT 0 0 1 rg /Helv 14 Tf 6 20 Td "
     "(free text original) Tj ET", "free text original", True, None),
]
ROTATED_MARKS = {("Text", 300), ("Square", 350), ("FreeText", 300),
                 ("Highlight", 50)}
RICH = ('<?xml version="1.0"?><body xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/" '
        'xfa:APIVersion="Acrobat:23.6.0" xfa:spec="2.0.2">')
OFFSET_DATES = (b"/CreationDate (D:20240101115900+01'00') "
                b"/M (D:20240101120000+01'00') /F 28")


def foreign_pdf(path):
    """Page 1: Text, Highlight, Square, Circle, Stamp and FreeText marks (and an
    Ink, which PdfPane does not read) with their OWN /AP, /RC, /NM,
    /Subj and popups (one plain, one holding a /Contents copy), as Acrobat
    and Preview write them; page 2 the same without /AP, plus a callout
    FreeText (/IT /FreeTextCallout, /CL, /RD [100 10 10 40], /LE) and a
    cloudy one (/BE, /RD [8 8 8 8]), each with its own /AP; page 3 /Rotate
    90 with own-/AP marks (no-update/mkfix.py and m/mkreal.py)."""
    pdf = GeneratedPdf(3)
    for page in range(3):
        with_ap = page != 1
        for kind, rect, extra, ap, contents, rc, popup in FOREIGN_MARKS:
            if page == 2 and (kind, rect[0]) not in ROTATED_MARKS:
                continue
            x0, y0, x1, y1 = rect
            number = pdf.new()
            contents += "" if with_ap else " noap"
            parts = ["/Type /Annot /Subtype /%s /Rect [%g %g %g %g]"
                     % (kind, x0, y0, x1, y1), "/Contents (%s)" % contents,
                     "/T (Colleague) /M (D:20240101120000Z) /CreationDate "
                     "(D:20240101115900Z) /F 4 /Subj (%s) /NM (nm-%s-%d)"
                     % (kind, kind, number), extra]
            if rc:
                parts.append('/RC (<?xml version="1.0"?><body xmlns='
                             '"http://www.w3.org/1999/xhtml"><p>%s</p>'
                             '</body>)' % contents)
            if with_ap:
                parts.append("/AP << /N %d 0 R >>"
                             % pdf.form(x1 - x0, y1 - y0, ap))
            pop = None
            if popup is not None and with_ap:
                pop = pdf.popup(number, [x1, y1 - 80, x1 + 160, y1],
                                ("/Contents (%s)" % contents).encode("latin-1")
                                if popup == "contents" else b"")
                parts.append("/Popup %d 0 R" % pop)
            pdf.put(page, number, ("<< %s >>" % " ".join(parts))
                    .encode("latin-1"), pop)
    ds = (b"/DS (font: Helvetica,sans-serif 12.0pt; text-align:left; "
          b"color:#000000)")
    callout = pdf.new()
    pdf.put(1, callout, (
        b"<< /Type /Annot /Subtype /FreeText /IT /FreeTextCallout "
        b"/Rect [300 600 500 700] /CL [310 610 350 650 400 650] "
        b"/RD [100 10 10 40] /LE /OpenArrow /BS << /W 1 >> /C [1 1 0.8] "
        b"/DA (0 0 1 rg /Helv 10 Tf 0 0 1 RG) " + ds +
        b" /Contents (callout old) /RC (" + RICH.encode() +
        b"<p>callout old</p></body>) /NM (ft-0002) /T (Alice) /Subj (Callout) "
        + OFFSET_DATES + b" /AP << /N %d 0 R >> >>" % pdf.form(
            200, 100, "0 0 1 RG 1 w 10 10 m 50 50 l 100 50 l S 1 1 0.8 rg "
            "100.5 10.5 89 49 re B BT /Helv 10 Tf 0 0 1 rg 105 45 Td "
            "(callout old) Tj ET")))
    cloudy = pdf.new()
    pdf.put(1, cloudy, (
        b"<< /Type /Annot /Subtype /FreeText /Rect [50 300 250 400] "
        b"/BE << /S /C /I 1 >> /RD [8 8 8 8] /BS << /W 1 >> /C [0.8 1 0.8] "
        b"/DA (0 0 0 rg /Helv 12 Tf) /Contents (cloudy old) /NM (ft-0003) "
        b"/T (Alice) " + OFFSET_DATES + b" /AP << /N %d 0 R >> >>" % pdf.form(
            200, 100, "0.8 1 0.8 rg 8 8 184 84 re f BT /Helv 12 Tf 0 g 12 70 "
            "Td (cloudy old) Tj ET")))
    return pdf.write(path, rotate=(2,))


def noap_pdf(path):
    """Page 1: a Line with /Cap true and its own /AP drawing its caption, a
    Text whose Popup carries /Contents, /T, /M and /RC copies, and a Text
    with a plain Popup; page 2: Text, Square, Circle and Stamp with no /AP,
    and a Line (m/mkline.py)."""
    pdf = GeneratedPdf(2)
    who = b"/T (Colleague) /M (D:20240101120000Z) /F 4"
    caption = (b"0 0 1 RG 1 w 0 10 m 300 10 l S BT /Helv 10 Tf 0 0 1 rg "
               b"120 14 Td (caption old) Tj ET")
    line = pdf.new()
    pdf.put(0, line, b"<< /Type /Annot /Subtype /Line /Rect [100 390 400 420] "
            b"/L [100 400 400 400] /Cap true /C [0 0 1] /Contents (caption old)"
            b" %s /AP << /N %d 0 R >> >>"
            % (who, pdf.form(300, 30, caption.decode())))
    copies = pdf.new()
    pop = pdf.popup(copies, [320, 440, 480, 520],
                    b"/Contents (popup copies) /T (Colleague) "
                    b"/M (D:20240101120000Z) /RC (<p>popup copies</p>)")
    pdf.put(0, copies, b"<< /Type /Annot /Subtype /Text /Rect [300 500 320 520]"
            b" /C [1 1 0] /Contents (popup copies) %s /Popup %d 0 R "
            b"/RC (<p>popup copies</p>) >>" % (who, pop), pop)
    plain = pdf.new()
    pop = pdf.popup(plain, [120, 540, 280, 620])
    pdf.put(0, plain, b"<< /Type /Annot /Subtype /Text /Rect [100 600 120 620] "
            b"/C [0 1 0] /Contents (plain popup) %s /Popup %d 0 R >>"
            % (who, pop), pop)
    for body in (b"/Subtype /Text /Rect [300 500 320 520] /C [1 1 0] "
                 b"/Contents (noap text)",
                 b"/Subtype /Square /Rect [350 100 450 200] /C [1 0 0] "
                 b"/BS << /W 1 >> /Contents (noap square)",
                 b"/Subtype /Circle /Rect [400 300 500 400] /C [0 0 1] "
                 b"/BS << /W 1 >> /Contents (noap circle)",
                 b"/Subtype /Stamp /Rect [220 230 380 280] /Name /Approved "
                 b"/Contents (noap stamp)",
                 b"/Subtype /Line /Rect [100 690 400 720] /L [100 700 400 700] "
                 b"/Cap true /C [0 0 1] /Contents (noap caption)"):
        pdf.put(1, pdf.new(), b"<< /Type /Annot %s %s >>" % (body, who))
    return pdf.write(path)


def popup_pdf(path):
    """r1's popup shapes (m/mkreal.py), each with its own /AP: D, a
    Highlight whose popup carries /Contents, /T, /M and /RC copies; F1 and
    F2, sharing one popup whose /Parent is F1; G, whose popup holds /RC
    only; H, whose /Contents is an indirect string its popup shares.
    Returns {name: object number}, the popups' included."""
    pdf = GeneratedPdf(1)
    icon = ("1 0.82 0 rg 0 0 0 RG 0.5 w 0.25 0.25 19.5 19.5 re B 0 g "
            "4 12 m 16 12 l S 4 8 m 16 8 l S")
    d = pdf.new()
    pd = pdf.popup(d, [300, 560, 480, 640],
                   b"/Contents (hl \\200 bullet) /T (Alice) "
                   b"/M (D:20240101120000+01'00') /RC (<p>hl \\200 bullet</p>)")
    pdf.put(0, d, b"<< /Type /Annot /Subtype /Highlight /Rect [50 600 300 620] "
            b"/QuadPoints [60 615 290 615 60 602 290 602] /C [1 1 0] /CA 1 "
            b"/Contents (hl \\200 bullet) /RC (<p>hl \\200 bullet</p>) "
            b"/NM (a1b2c3d4-0004) /T (Alice) /Subj (Highlight) " + OFFSET_DATES
            + b" /AP << /N %d 0 R >> /Popup %d 0 R >>"
            % (pdf.form(250, 20, "1 1 0 rg 10 2 230 13 re f"), pd), pd)
    f1, f2 = pdf.new(), pdf.new()
    ps = pdf.popup(f1, [150, 420, 330, 500],
                   b"/Contents (shared one) /T (Alice) "
                   b"/M (D:20240101120000+01'00')")
    pdf.put(0, f1, b"<< /Type /Annot /Subtype /Text /Rect [150 500 170 520] "
            b"/C [0 1 0] /Contents (shared one) /NM (a1b2c3d4-0006) /T (Alice) "
            + OFFSET_DATES + b" /AP << /N %d 0 R >> /Popup %d 0 R >>"
            % (pdf.form(20, 20, icon), ps), ps)
    pdf.put(0, f2, b"<< /Type /Annot /Subtype /Text /Rect [180 500 200 520] "
            b"/C [0 0 1] /Contents (shared two) /NM (a1b2c3d4-0007) /T (Alice) "
            + OFFSET_DATES + b" /AP << /N %d 0 R >> /Popup %d 0 R >>"
            % (pdf.form(20, 20, icon), ps))
    g = pdf.new()
    pg = pdf.popup(g, [210, 320, 390, 400], b"/RC (<p>rc only popup</p>)")
    pdf.put(0, g, b"<< /Type /Annot /Subtype /Text /Rect [210 400 230 420] "
            b"/C [1 0 1] /Contents (rc only popup) /RC (<p>rc only popup</p>) "
            b"/NM (a1b2c3d4-0008) /T (Alice) " + OFFSET_DATES
            + b" /AP << /N %d 0 R >> /Popup %d 0 R >>"
            % (pdf.form(20, 20, icon), pg), pg)
    h = pdf.new()
    shared = pdf.new(b"(indirect contents)")
    ph = pdf.popup(h, [260, 220, 440, 300], b"/Contents %d 0 R" % shared)
    pdf.put(0, h, b"<< /Type /Annot /Subtype /Text /Rect [260 300 280 320] "
            b"/C [0 1 1] /Contents %d 0 R /NM (a1b2c3d4-0009) /T (Alice) "
            % shared + OFFSET_DATES + b" /AP << /N %d 0 R >> /Popup %d 0 R >>"
            % (pdf.form(20, 20, icon), ph), ph)
    pdf.write(path)
    return {"D": d, "F1": f1, "F2": f2, "G": g, "H": h, "shared popup": ps}


# Every /Annots entry of every page, raw: one D line per key, the /AP /N
# stream's decoded bytes as JSON (no-update/dump.js).
DUMP_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
var n = doc.countPages();
function show(v) {
	try { return String(v); } catch (e) { return "?" + e; }
}
function bytes(nn) {
	try {
		if (!nn.isStream()) return "(not a stream) " + show(nn);
		var b = nn.readStream();
		if (typeof b.asString === "function") return b.asString();
		var cs = [];
		for (var i = 0; i < b.length; i++) cs.push(String.fromCharCode(b[i]));
		return cs.join("");
	} catch (x) { return "ERR " + x; }
}
for (var i = 0; i < n; i++) {
	var arr = doc.findPage(i).get("Annots");
	if (!arr || !arr.isArray()) continue;
	for (var j = 0; j < arr.length; j++) {
		var e = arr.get(j);
		var num = e.isIndirect() ? e.asIndirect() : 0;
		var keys = [];
		e.forEach(function (v, k) { keys.push(String(k)); });
		keys.sort();
		for (var q = 0; q < keys.length; q++) {
			var k = keys[q], v = e.get(k), at = "D\t" + i + "\t" + num + "\t";
			if (k === "AP") {
				var nn = v.get("N"), keysN = [], others = [];
				print(at + "AP.N.bytes\t" + JSON.stringify(bytes(nn)));
				try { nn.forEach(function (vv, kk) { if (String(kk) !== "Length" && String(kk) !== "Filter") keysN.push(String(kk) + "=" + show(vv)); }); } catch (x) {}
				keysN.sort();
				print(at + "AP.N.dict\t" + JSON.stringify(keysN.join(" ")));
				print(at + "AP.N.ref\t" + (nn.isIndirect() ? nn.asIndirect() : 0));
				v.forEach(function (vv, kk) { if (String(kk) !== "N") others.push(String(kk)); });
				print(at + "AP.other\t" + others.join(","));
			} else if (k === "Popup" || k === "Parent") {
				print(at + k + "\t" + (v.isIndirect() ? v.asIndirect() + " 0 R" : show(v)));
			} else {
				print(at + k + "\t" + JSON.stringify(show(v)));
			}
		}
	}
}
"""


def raw_dump(backend, path):
    """{object number: {key: raw value}} of every /Annots entry."""
    rc, out, err = backend._run_js(DUMP_JS, path)
    if rc != 0:
        raise RuntimeError("dump: %r %r" % (rc, err[-300:]))
    found = {}
    for text in out.splitlines():
        if text.startswith("D\t"):
            _d, _page, number, key, value = text.split("\t", 4)
            found.setdefault(int(number), {})[key] = value
    return found


def changed(before, after):
    return {k for k in set(before) | set(after) if before.get(k) != after.get(k)}


def typed(annot):
    """The text typed into `annot`: a different one for every mark."""
    return "EDITED %s p%d o%d é✓" % (annot.kind, annot.page + 1, annot.obj)


def sent(mode, text):
    """What the edit writes for `text` under `mode` (EDIT_MODES)."""
    author, how = EDIT_MODES[mode]
    return (text if how == "claim" or not author
            else V._edited_by(text, author))


def rule2_keys(mode, record, dumped):
    """Rule 2's changed keys of a mark for `mode`: /Contents always; /RC
    where it had one; /M under the default and claim; /T under claim where
    the author differs."""
    want = {"Contents"} | ({"RC"} & set(dumped))
    if mode != "keep":
        want.add("M")
    if mode == "claim" and record.author != EDIT_MODES[mode][0]:
        want.add("T")
    return want


def near_rects(a, b):
    return (a is not None and b is not None and len(a.rects) == len(b.rects)
            and all(abs(x - y) < savenet.NEAR_PT for r, s in zip(a.rects, b.rects)
                    for x, y in zip(r, s)))


def promised(mode, before, after):
    """`after`'s author and date as `mode` promises against `before`."""
    if after is None:
        return False
    author = EDIT_MODES[mode][0]
    if mode == "default":
        return after.author == before.author and after.when != before.when
    if mode == "keep":
        return after.author == before.author and after.when == before.when
    return after.author == author and after.when != before.when


ORPHANED_OBJECT = re.compile(r"^PdfPane: not written.*object (\d+)", re.M)


def editable(annot):
    """A mark PdfPane reads, so can edit: Ink, Line and their kin have no
    rects (getRect throws on both tools)."""
    return annot.kind != "Ink" and bool(annot.rects)


def raw_save(tool, mode, path, choose):
    """One save of the ops `choose(records)` -> (removals, edits) picks
    from the file's read records: on 1.23.10 the tab's (note_annotation,
    remove_annotation, ctrl+s, its read after), on 1.28.5 write_pending
    and a read. Returns (backend, before, after records by (page, obj),
    the removals, the edits, the objects orphaned, the console)."""
    if tool == "1.23.10":
        backend = REAL
        view, viewer = open_tab(path)
        annots_ready(viewer)
        before = [a for page in sorted(viewer.annots_by_page)
                  for a in viewer.annots_by_page[page]]
        removals, edits = choose(before)
        with edit_mode(mode):
            for annot in removals:
                viewer.remove_annotation(annot)
            for annot in edits:
                viewer.note_annotation(annot, typed(annot))
            printed = console(lambda: (ctrl_s(view), run_for(1500)))
        annots_ready(viewer)
        printed += "\n" + (view.get_status("pdfpane_sync") or "")
        after = [a for page in sorted(viewer.annots_by_page)
                 for a in viewer.annots_by_page[page]]
        # An orphan's console line names its object; a line that names
        # none counts against every mark.
        orphaned = {int(n) for n in ORPHANED_OBJECT.findall(printed)}
        if not orphaned and ("not written" in printed
                             or "no longer fit" in printed):
            orphaned.add(-1)
    else:
        backend = win_mupdf()
        before = backend.annotations(path)
        removals, edits = choose(before)
        author, how = EDIT_MODES[mode]
        marks = ([V.PendingMark("remove", a,
                                base=savenet.note_text(a.contents))
                  for a in removals]
                 + [V.PendingMark("note", a, typed(a),
                                  base=savenet.note_text(a.contents))
                    for a in edits])
        done = []
        printed = console(lambda: done.append(V.write_pending(
            backend, path, None, marks, author, how)))
        flushed = done[0][3]
        sent_ops = {"remove": removals, "edit": edits}
        orphaned = {sent_ops[op][index].obj
                    for op, index, _why in flushed.orphans}
        after = backend.annotations(path)
    return (backend, before, {(a.page, a.obj): a for a in after}, removals,
            edits, orphaned, printed)


def resend(backend, path, mode, edits):
    """Each edit's op sent again, as an unsure save resends it, into a copy
    of the saved file: {object: the script's orphan reason, or
    "WRITTEN AGAIN"}."""
    again = os.path.join(os.path.dirname(path), "resent " +
                         os.path.basename(path))
    shutil.copy(path, again)
    author, how = EDIT_MODES[mode]
    done = V.write_pending(backend, again, None, [V.PendingMark(
        "note", a, typed(a), base=savenet.note_text(a.contents))
        for a in edits], author, how)[3]
    why = {a.obj: "WRITTEN AGAIN" for a in edits}
    for _op, index, reason in done.orphans:
        why[edits[index].obj] = reason
    return why


def raw_group(annot):
    """Row 1560's arm of a foreign_pdf mark."""
    if annot.kind == "FreeText":
        return "FreeTexts"
    return ("own /AP", "no /AP", "/Rotate 90")[annot.page]


MUPDF_FREETEXT = {"AP.N.bytes", "AP.N.dict", "AP.N.ref", "AP.other", "RD",
                  "Rect"}


@row(1560, [(tool, mode) for tool in ("1.23.10", "1.28.5")
            for mode in ("default", "keep", "claim")])
def _(tool, mode):
    """PdfPane's edit writes only the note (W1): every readable mark of
    foreign_pdf edited in one save, each with its own text, and checked by
    arm -- own /AP (page 1), no /AP (page 2), /Rotate 90 (page 3) and
    FreeTexts (typewriter, callout, cloudy, on the rotated page). (a) no
    "not written" line and no orphan, each mark's file text is what was
    sent; (b) a mark's changed raw keys EQUAL rule 2's set for the mode
    (an equality, never a subset): a non-FreeText's /AP, /Rect, /RD and
    /QuadPoints untouched, a FreeText's /AP (and on 1.28.5 /RD, /Rect) its
    redraw's; (c) the records after the read: rects within NEAR_PT, author
    and date as the mode promises; (d) a FreeText redrawn, its /RC gone,
    its READ rect within NEAR_PT; (e) the same op resent is orphaned
    "edited" under keep, "another" under the default and claim
    (OWN_WRITE_LEAVES). Red on master: (b), (c) on own /AP, /Rotate 90 and
    no /AP (update() writes mupdf's /AP and /Rect), (e) under keep on own
    /AP. Reverts: R2 setters for non-FreeText -- (b), (c) on own /AP and
    /Rotate 90, (e) under keep on 1.28.5; R3 FreeText raw -- (d); R4 each
    op matched just before its write -- no /AP (a); R9 the mark's /RC kept
    -- (b) where it had one; R10 /M by the wrong mode -- (b), (c); R11 /T
    without claim -- (b), (c) under keep; R1 update() after the raw write
    shows nothing."""
    tag = "row 1560 (%s, %s)" % (tool, mode)
    if tool == "1.28.5" and win_mupdf() is None:
        not_run(tag)
        return
    path = foreign_pdf(os.path.join(folder(), "foreign %s.pdf" % mode))
    backend = REAL if tool == "1.23.10" else win_mupdf()
    dumped = raw_dump(backend, path)
    backend, before, after, _rm, edits, orphaned, printed = raw_save(
        tool, mode, path, lambda marks: ([], [a for a in marks
                                             if editable(a)]))
    now = raw_dump(backend, path)
    file_text = {(a.page, a.obj): a.contents
                 for a in backend.annotations(path)}
    why = resend(backend, path, mode, edits)
    want_why = "edited" if mode == "keep" else "another"
    print("%s: orphaned %r; console %r" % (tag, sorted(orphaned),
                                           printed[-300:]))
    for group in ("own /AP", "no /AP", "/Rotate 90", "FreeTexts"):
        marks = [a for a in edits if raw_group(a) == group]
        bad = {"a": [], "b": [], "c": [], "d": [], "e": []}
        for a in marks:
            label = "%s p%d o%d" % (a.kind, a.page + 1, a.obj)
            b0, b1 = dumped.get(a.obj, {}), now.get(a.obj, {})
            text = sent(mode, typed(a))
            if a.obj in orphaned or -1 in orphaned or file_text.get(
                    (a.page, a.obj)) != text:
                bad["a"].append((label, file_text.get((a.page, a.obj))))
            keys = changed(b0, b1)
            if a.kind == "FreeText":
                keys -= MUPDF_FREETEXT
            want = rule2_keys(mode, a, b0)
            if keys != want:
                bad["b"].append((label, sorted(keys), sorted(want)))
            reread = after.get((a.page, a.obj))
            if not (near_rects(a, reread) and promised(mode, a, reread)
                    and reread.contents == text):
                bad["c"].append((label, reread and (reread.rects,
                                                    reread.author,
                                                    reread.when)))
            if a.kind == "FreeText" and not (
                    "AP.N.bytes" in changed(b0, b1) and "RC" not in b1
                    and near_rects(a, reread)):
                bad["d"].append(label)
            if why.get(a.obj) != want_why:
                bad["e"].append((label, why.get(a.obj)))
        print("%s %s: %d marks; %r" % (tag, group, len(marks), bad))
        check("%s %s: (a) no orphan, each mark's file text is what was "
              "sent" % (tag, group), marks and not bad["a"], repr(bad["a"]))
        check("%s %s: (b) each mark's changed keys equal rule 2's"
              % (tag, group), not bad["b"], repr(bad["b"][:3]))
        check("%s %s: (c) the read records: rects within NEAR_PT, author "
              "and date as the mode promises" % (tag, group), not bad["c"],
              repr(bad["c"][:3]))
        if group == "FreeTexts":
            check("%s %s: (d) redrawn, its /RC gone, its read rect kept"
                  % (tag, group), not bad["d"], repr(bad["d"]))
        check("%s %s: (e) the op resent is orphaned %r" % (tag, group,
                                                           want_why),
              not bad["e"], repr(bad["e"][:3]))


RAW_PLANS = {"remove+edit": (["Text"], ["Square"]),
             "remove+remove": (["Text", "Square"], []),
             "edit+edit": ([], ["Square", "Circle"]),
             "remove+edit+edit": (["Stamp"], ["Text", "Circle", "Square"])}


@row(1561, [(tool, arm) for tool in ("1.23.10", "1.28.5")
            for arm in RAW_PLANS])
def _(tool, arm):
    """Every op matched before the save's first write (W2-W4): noap_pdf's
    page 2 (Text, Square, Circle, Stamp without /AP), mode default -- one
    save of the arm's removals and edits. No "not written" line and no
    orphan, every removed mark gone from the file, every edit's text in it.
    Red on master: remove+edit and remove+remove on both tools,
    remove+edit+edit on 1.23.10 (the console's "not written (changed by
    another program): Square on page 2, object N"); edit+edit green. Revert
    R4 (each op matched just before its own write): every arm red, on both
    tools."""
    tag = "row 1561 (%s, %s)" % (tool, arm)
    if tool == "1.28.5" and win_mupdf() is None:
        not_run(tag)
        return
    path = noap_pdf(os.path.join(folder(), "noap %s.pdf"
                                 % arm.replace("+", " ")))
    going, noted = RAW_PLANS[arm]

    def choose(marks):
        page = {a.kind: a for a in marks if a.page == 1}
        return [page[k] for k in going], [page[k] for k in noted]
    backend, _before, _after, removals, edits, orphaned, printed = raw_save(
        tool, "default", path, choose)
    in_the_file = {(a.page, a.obj): a.contents
                   for a in backend.annotations(path)}
    gone = [in_the_file.get((a.page, a.obj)) for a in removals]
    texts = [in_the_file.get((a.page, a.obj)) for a in edits]
    print("%s: removed %r edited %r orphaned %r console %r"
          % (tag, gone, texts, sorted(orphaned), printed[-300:]))
    check("%s: every removal and edit on a page of marks without /AP is "
          "written, none orphaned" % tag,
          not orphaned and gone == [None] * len(removals)
          and texts == [typed(a) for a in edits],
          repr((gone, texts, sorted(orphaned), printed[-300:])))


@row(1562, [(tool, arm) for tool in ("1.23.10", "1.28.5")
            for arm in ("default", "keep", "claim", "F2 alone")])
def _(tool, arm):
    """The mark's own popup follows; a shared popup does not (W5): noap_pdf
    page 1 and popup_pdf, every mark edited in one save per file (F1's op
    before F2's, each mark its own text) under the arm's mode, or only F2
    ("F2 alone", default). An own popup (its /Parent the edited mark): each
    copy it carries of /Contents, /T, /M equals the mark's new value where
    the mark's moved and is unchanged where not (H's indirect entry
    included), its /RC is gone (D's, G's /RC-only popup), and its changed
    keys are exactly those; the plain popup is identical; the popup F2
    shares but F1 owns is identical in "F2 alone" and carries F1's text,
    never F2's, when both are edited. Red on master: the copies, the /RC
    and the exact keys. Reverts: R5 the popup left out -- the copies, /RC
    and exact keys; R7 the /Parent check off -- the shared popup, in "F2
    alone" and with every mark; R8 the popup's /RC deleted only with a
    /Contents copy -- G's /RC; R12 the popup's keys put whether it carries
    them or not -- the plain popup and the exact keys."""
    tag = "row 1562 (%s, %s)" % (tool, arm)
    if tool == "1.28.5" and win_mupdf() is None:
        not_run(tag)
        return
    mode = "default" if arm == "F2 alone" else arm
    where = folder()
    named = popup_pdf(os.path.join(where, "popups %s.pdf" % arm))
    files = [os.path.join(where, "popups %s.pdf" % arm)]
    if arm != "F2 alone":
        files.append(noap_pdf(os.path.join(where, "noap popups %s.pdf"
                                           % arm)))
    backend = REAL if tool == "1.23.10" else win_mupdf()
    bad = {"copies": [], "rc": [], "plain": [], "exact": [], "shared": [],
           "written": []}
    for path in files:
        dumped = raw_dump(backend, path)
        only_f2 = arm == "F2 alone"

        def choose(marks):
            edits = sorted((a for a in marks if a.page == 0 and editable(a)
                            and (not only_f2 or a.obj == named["F2"])),
                           key=lambda a: a.obj)
            return [], edits
        backend, _b, after, _r, edits, orphaned, printed = raw_save(
            tool, mode, path, choose)
        now = raw_dump(backend, path)
        print("%s %s: edited %r orphaned %r console %r"
              % (tag, os.path.basename(path), [a.obj for a in edits],
                 sorted(orphaned), printed[-200:]))
        if orphaned or not edits:
            bad["written"].append((os.path.basename(path), sorted(orphaned)))
        moved = {}
        for a in edits:
            b0, b1 = dumped[a.obj], now[a.obj]
            moved[a.obj] = changed(b0, b1)
            if "Popup" not in b0:
                continue
            pop = int(b0["Popup"].split()[0])
            p0, p1 = dumped[pop], now[pop]
            if p0.get("Parent") != "%d 0 R" % a.obj:
                continue            # F2's: F1 owns it (checked below)
            label = "%s o%d popup %d" % (a.kind, a.obj, pop)
            for key in ("Contents", "T", "M"):
                if key in p0 and p1.get(key) != (
                        b1.get(key) if key in moved[a.obj] else p0[key]):
                    bad["copies"].append((label, key, p0[key], p1.get(key)))
            if "RC" in p1:
                bad["rc"].append(label)
            want = ({"RC"} & set(p0)) | {k for k in ("Contents", "T", "M")
                                         if k in p0 and k in moved[a.obj]}
            if changed(p0, p1) != want:
                bad["exact"].append((label, sorted(changed(p0, p1)),
                                     sorted(want)))
            if not {"Contents", "T", "M", "RC"} & set(p0) and p0 != p1:
                bad["plain"].append(label)
        if path == files[0]:
            shared = named["shared popup"]
            p0, p1 = dumped[shared], now[shared]
            if only_f2 and p0 != p1:
                bad["shared"].append(("F2 alone", sorted(changed(p0, p1))))
            if not only_f2 and not (
                    p1.get("Contents") == now[named["F1"]]["Contents"]
                    != now[named["F2"]]["Contents"]):
                bad["shared"].append(("all marks", p1.get("Contents")))
    print("%s: %r" % (tag, bad))
    check("%s: every edit written, none orphaned" % tag, not bad["written"],
          repr(bad["written"]))
    if arm != "F2 alone":
        check("%s: an own popup's copies follow the mark's moved keys, the "
              "rest unchanged" % tag, not bad["copies"],
              repr(bad["copies"][:3]))
        check("%s: every own popup's /RC is gone" % tag, not bad["rc"],
              repr(bad["rc"]))
        check("%s: the plain popup is identical" % tag, not bad["plain"],
              repr(bad["plain"]))
        check("%s: each own popup's changed keys are exactly its /RC and "
              "the copies the mark moved" % tag, not bad["exact"],
              repr(bad["exact"][:3]))
        check("%s: the popup F1 owns carries F1's text, never F2's" % tag,
              not bad["shared"], repr(bad["shared"]))
    else:
        check("%s: the popup F1 owns is identical after F2's edit" % tag,
              not bad["shared"], repr(bad["shared"]))


# ------------------------------------------------------------------- run

def capture(fn):
    """What fn prints, still printed."""
    import io
    import contextlib
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        fn()
    out = buffer.getvalue()
    sys.stdout.write(out)
    return out


# The rows of the read-back machinery, dormant under F1: each runs under
# THE BELT (the buffer's reload_file_on_change kept true), the one state in
# which that machinery still acts.
BELT_ROWS = {125, 132, 136, 154, 155, 159, 162, 165, 178, 211, 249}

wanted = [int(a) for a in sys.argv[1:] if a.isdigit()]
only_model = "model" in sys.argv[1:] and not wanted
for number in sorted(ROWS):
    if (wanted and number not in wanted) or only_model:
        continue
    BELT[0] = False
    reset()
    check("row %d: the control tab saves intact and writes its mark"
          % number, control())
    fn, runs = ROWS[number]
    for run in runs or [()]:
        reset()
        BELT[0] = number in BELT_ROWS
        try:
            fn(*run)
        except Exception as e:
            traceback.print_exc()
            check("row %d ran to its end%s" % (number, " (%s, %s)" % run
                                               if run else ""), False,
                  repr(e))
        sentinel(number)
if not only_model and (not wanted or "once" in sys.argv[1:]):
    once_only()
if not wanted or "model" in sys.argv[1:]:
    reset()
    model_checks()
reset()
check("row 255 (b4): [model] no status value and no status message holds a "
      "newline, across every row run (B-1)", not NEWLINES,
      repr(NEWLINES[:3]))
check("row 71: [model] the lift: no edit refused on a read-only buffer, "
      "across every row run", not REFUSED_EDITS, repr(REFUSED_EDITS[:5]))
print("model fallbacks touched (no-ops):", sorted(UNKNOWN))
print()
if NOT_RUN:
    print("NOT RUN (no mutool 1.28.5; PDFPANE_MUTOOL_WIN unset): %d arm(s): "
          "%s" % (len(NOT_RUN), "; ".join(NOT_RUN)))
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

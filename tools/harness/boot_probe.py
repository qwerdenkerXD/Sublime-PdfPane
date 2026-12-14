"""boot.py and core/ under Sublime 4213's REAL plugin loader, headless (SUB+).

    PDFPANE_SUBLIME_PLUGIN=<4213's Lib/python314/sublime_plugin.py> \\
        python3 tools/harness/boot_probe.py [ORDER ROW]

Every row, on both unload orders, or one row on one order:
  ORDER  314  4213's py314 unload_plugin: sys.modules.pop FIRST, then the hook
         33   the py33 (and, believed, 4107-4199's py38) order: the hook first
  ROW    see ROWS below; a "control" row must FAIL, as designed

Sublime's loader is Sublime's code and is never part of this repository: it is
read from PDFPANE_SUBLIME_PLUGIN (the dev rig's own 4213 copy). Without it the
probe says SKIPPED and exits 0, which is how probes.sh runs it; its rows count
only in a run with the variable set.

Each row runs in a fresh folder of its own, on a COPY of the tree (a row may
break and fix its files), with the harness's sublime.py beside it and the
loader as sublime_plugin. What is real: registration, the class scan of
boot.py's dict, reload_plugin / unload_plugin, the listener dispatch and the
command registry are Sublime's own code; PdfPane is the copy; mutool is real.
What is a fake: views and windows (no drawing; a retarget does NOT read the
file into the buffer, so the buffer always holds page lines -- the dangerous
case), and the routes, each modelled by the call Sublime makes for it:
  R-boot'  a save of boot.py with new bytes: reload_plugin("PdfPane.boot")
  R-off    PdfPane disabled and enabled: unload_plugin, then reload_plugin
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = "PdfPane"

#: (row, "pass" or "control"): a control row FAILS as designed.
ROWS = [
    ("start", "pass"),
    ("upgrade", "pass"),
    ("upgrade-nopurge", "control"),
    ("j1", "pass"),
    ("init-raises-unvouched", "pass"),
    ("mixin-raises", "pass"),
    ("command-anywhere", "pass"),
    ("leak-offon", "pass"),
    ("l8-no-effects", "pass"),
    ("l8-planted", "control"),
    ("offon", "pass"),
    ("offon-nodetach", "control"),
    ("removal", "pass"),
    ("transient", "pass"),
    ("detach-raises", "pass"),
    ("give-back-missing", "pass"),
    ("detach-names", "pass"),
    ("entry-save-broken-entry", "pass"),
    ("entry-save-broken-core", "pass"),
    ("mark-lifetime", "pass"),
    ("stuck-writer", "pass"),
    ("stuck-unvouched", "pass"),
    ("stuck-nocore", "pass"),
    ("start-raises", "pass"),
    ("core-broken-at-start", "pass"),
    ("forward-stand-in", "pass"),
    ("saving-rebuild", "pass"),
    ("rv-waiter-in-gap", "pass"),
    ("rv-waiter-in-gap-windows", "pass"),
    ("x-unload-raises", "pass"),
    ("l4-alone", "pass"),
    ("x-clone-off", "pass"),
    ("x-unkeyed-clone-off", "pass"),
    ("x-twin-off", "pass"),
    ("x-group-raises", "pass"),
    ("x-leaf-names", "pass"),
    ("x-orphan-off", "pass"),
    ("x-orphan-giveback", "pass"),
    ("x-erase-raise", "pass"),
    ("x-mark-unset", "pass"),
    ("x-step1-raises", "pass"),
    ("x-retarget-fails", "pass"),
    ("x-giveback-unnamed", "pass"),
    ("x-nameless-caption", "pass"),
    ("x-facts-raise", "pass"),
    ("y-nocore-foreign", "pass"),
    ("y-nameless-on", "pass"),
    ("y-others-untouched", "pass"),
    ("y-clone-made-off", "pass"),
    ("y-redetach-giveback-fails", "pass"),
    ("retired-cancel", "pass"),
    ("pwfocus-kinds", "pass"),
    ("retired-timer", "pass"),
    ("host-find-mark", "pass"),
    ("host-late-line", "pass"),
    ("late-callback", "pass"),
    ("note-retired", "pass"),
    ("host-typed-after", "pass"),
    ("adopted-late", "pass"),
    ("host-failed-start", "pass"),
    ("host-token-fresh", "pass"),
    ("scratch-three", "pass"),
    ("leak-reload", "pass"),
    ("c4-closed-writes", "pass"),
    ("c4-close-raises", "pass"),
    ("stuck-diverted", "pass"),
    ("stuck-held", "pass"),
    ("x-stuck-then-off", "pass"),
    ("stuck-save", "pass"),
    ("stuck-a2", "pass"),
    ("stuck-clone", "pass"),
    ("stuck-handover", "pass"),
    ("stuck-k0", "pass"),
    ("stuck-restart", "pass"),
    ("stuck-nocore-start", "pass"),
    ("entry-save", "pass"),
    ("entry-save-noanchor", "control"),
    ("offon-carried", "pass"),
    ("password-never-off", "pass"),
    ("made-saved", "pass"),
    ("kept-not-retried", "pass"),
    ("13b", "pass"),
    ("search-carried", "pass"),
    ("flags-plain", "pass"),
    ("marks-identity", "pass"),
    ("reading-vouched", "pass"),
    ("reading-offon", "pass"),
    ("closed-carried", "pass"),
    ("renderer-changed", "pass"),
    ("renderer-fails", "pass"),
    ("midwrite", "pass"),
    ("stale-geom", "pass"),
    ("dirty-through", "pass"),
    ("fallback-carried", "pass"),
    ("backend-carried", "pass"),
    ("start-raises-carried", "pass"),
    ("saving-rebuild-stuck-clone", "pass"),
    ("stuck-held-nameless", "pass"),
    ("rv-kept-carried", "pass"),
    ("rv-stuck-twice", "pass"),
    ("boot-edited", "pass"),
    ("vouch-then-off", "pass"),
    ("b40-planted", "control"),
    # B40's control: a valid PDF written over v.pdf outside his save (G2).
    ("rv-b40-valid-write", "control"),
    ("x-stuck-off-syntax", "pass"),
    ("x-stuck-off-syntax@clears", "pass"),
    ("x-stuck-caption-name", "pass"),
    ("x-stuck-caption-name@clears", "pass"),
    ("stuck-save@clears", "pass"),
    # B40's controls under the strict rule (step-4b review).
    ("rv-b40-write-then-save", "control"),
    ("rv-b40-write-inside-save", "control"),
    ("x-refused-no-c", "pass"),
    ("x-refused-no-c@clears", "pass"),
    ("x-refused-twice-no-c", "pass"),
    ("x-refused-twice-no-c@clears", "pass"),
    ("stuck-saveas-off", "pass"),
    ("stuck-saveas-off@clears", "pass"),
    ("x-nametab-no-c", "pass"),
    ("x-nametab-no-c@clears", "pass"),
    ("x-k-cap", "pass"),
    ("x-k-cap@clears", "pass"),
    # The caption sweep: each row in both modes (the model's set_name keeps
    # the name, or clears it on a changed caption).
    ("stuck-writer@clears", "pass"),
    ("x-giveback-caption", "pass"),
    ("x-giveback-caption@clears", "pass"),
    ("x-prepare-caption", "pass"),
    ("x-prepare-caption@clears", "pass"),
    ("x-nametab-caption", "pass"),
    ("x-nametab-caption@clears", "pass"),
    ("x-saveas-adopt-caption", "pass"),
    ("x-saveas-adopt-caption@clears", "pass"),
    ("x-open-caption", "pass"),
    ("x-open-caption@clears", "pass"),
    ("stuck-unvouched@clears", "pass"),
    ("stuck-nocore@clears", "pass"),
    ("x-mark-unset@clears", "pass"),
    ("x-stuck-then-off@clears", "pass"),
    ("stuck-a2@clears", "pass"),
    # The fold (BS-5): every Plain Text branch of the detach erases the
    # pages first; the core's close after it raises nothing.
    ("fo7-detach-erase", "pass"),
    # R-START (the coldstart design rev 2.1): Sublime's start, through its
    # real loader, takes a PDF read before the plugin host loaded; a reload
    # and an off/on take none -- those two are PREMISE PINS, green both
    # ways: the real loader hands a later load no on_init for PdfPane's
    # listener (its module is core.pdfpane, never PdfPane.boot), so no
    # product revert can redden them.
    ("coldstart", "pass"),
    ("coldstart-reload", "pass"),
    ("coldstart-offon", "pass"),
    # The removal (the removal design rev 4.2, 5b): each with its named
    # revert, which turns it red.
    ("rm-clean", "pass"),
    ("rm-clean-flip", "pass"),
    ("rm-clean-false", "pass"),
    ("rm-dirty", "pass"),
    ("rm-dirty-copy", "pass"),
    ("rm-dirty-stalecopy", "pass"),
    ("rm-dirty-one", "pass"),
    ("rm-savednote-one", "pass"),
    ("rm-dirty-named", "pass"),
    ("rm-dirty-twin", "pass"),
    ("rm-d7", "pass"),
    ("rm-orphan", "pass"),
    ("rm-reinstall", "pass"),
    ("rm-reinstall-hidden", "pass"),
    ("rm-reinstall-clone", "pass"),
    ("rm-savednote", "pass"),
    ("rm-stuck-copy", "pass"),
    ("rm-stuck-marks", "pass"),
    ("rm-stuck-held", "pass"),
    ("rm-stuck-plain", "pass"),
    ("rm-stuck-reinstall", "pass"),
    ("rm-stuck-restart", "pass"),
    ("rm-report", "pass"),
    ("rm-files", "pass"),
    ("rm-files-hand", "pass"),
    ("rm-order", "pass"),
    ("rm-places-event", "pass"),
    ("rm-places-nowhere", "pass"),
    ("rm-places-disable", "pass"),
    ("rm-panels", "pass"),
    ("rm-print", "pass"),
    ("rm-print-disable", "pass"),
    ("rm-print-fork", "pass"),
    ("rm-late", "pass"),
    ("rm-handoff", "pass"),
    ("rm-nocore", "pass"),
    ("rm-close-events", "pass"),
    ("rm-async-across", "pass"),
    ("rm-zip-disable", "pass"),
    ("rm-zip-removed", "pass"),
    ("rm-zip-event", "pass"),
    ("rm-override", "pass"),
    ("rm-bootgone", "pass"),
    ("rm-unmanaged", "pass"),
    ("rm-lateunload", "pass"),
    ("rm-corruptzip", "pass"),
    ("rm-upgrade", "pass"),
    ("rm-stale", "pass"),
    ("rm-routes-stub", "pass"),
    ("rm-routes-missing", "pass"),
    ("rm-routes-raises", "pass"),
    ("rm-routes-unmanaged", "pass"),
]
ORDERS = ("314", "33")

#: The removal design's 5a.4: rows whose PdfPane is Package Control's
#: .sublime-package in Installed Packages. "zip": no folder in Packages at
#: all (a folder there is an override, and would make package_nowhere()
#: False whatever its zip half does); the tree is staged beside, served to
#: the real loader's PackagePathFinder through a fake sublime_api.
#: "zip+folder": a zip under a folder of his in Packages, which loads.
ZIP_ROWS = {"rm-zip-disable": "zip", "rm-zip-removed": "zip",
            "rm-zip-event": "zip",
            "rm-lateunload": "zip", "rm-corruptzip": "zip",
            "rm-override": "zip+folder"}


def _repo():
    """The tree: beside this file as probes.sh links it, else the checkout
    this file is in."""
    linked = os.path.join(HERE, PKG)
    return os.path.realpath(linked if os.path.isdir(linked)
                            else os.path.join(HERE, "..", ".."))


def _run_row(loader, order, row):
    """(exit code, output) of one row on one order, in a folder of its own."""
    repo = _repo()
    folder = tempfile.mkdtemp(prefix="boot_probe-%s-%s-" % (order, row))
    staged = ZIP_ROWS.get(row.partition("@")[0]) == "zip"
    try:
        shutil.copytree(repo, os.path.join(folder, "stage" if staged else "",
                                           PKG), symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "docs",
                                                      "__pycache__"))
        for name in ("sublime.py", "clipboard_guard.py", "laid_out.py"):
            shutil.copy(os.path.join(repo, "tools", "harness", name), folder)
        shutil.copy(loader, os.path.join(folder, "sublime_plugin.py"))
        shutil.copy(os.path.abspath(__file__), folder)
        env = dict(os.environ, TMPDIR=folder, PYTHONDONTWRITEBYTECODE="1")
        try:
            done = subprocess.run(
                [sys.executable, os.path.basename(__file__), "--in", order,
                 row], cwd=folder, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=300)
            return done.returncode, done.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired as e:
            return -1, (e.stdout or b"").decode("utf-8", "replace") + \
                "\nTIMED OUT"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def runner(args):
    loader = os.environ.get("PDFPANE_SUBLIME_PLUGIN")
    if not loader:
        print("boot_probe: SKIPPED (no PDFPANE_SUBLIME_PLUGIN)")
        return 0
    if not os.path.isfile(loader):
        print("boot_probe: PDFPANE_SUBLIME_PLUGIN is not a file: %s" % loader)
        return 2
    kinds = dict(ROWS)
    if args:
        if len(args) != 2 or args[0] not in ORDERS or args[1] not in kinds:
            print(__doc__)
            return 2
        plan = [(args[0], args[1])]
    else:
        plan = [(order, row) for order in ORDERS for row, _kind in ROWS]
    wrong = []
    for order, row in plan:
        code, out = _run_row(loader, order, row)
        if len(plan) == 1:
            print(out)
        passed = code == 0 and out.rstrip().endswith("ALL PASS")
        expected = passed if kinds[row] == "pass" else (
            code == 1 and "FAILED" in out.rstrip().splitlines()[-1])
        verdict = ("PASS" if passed else "FAIL") + (
            " (control: fails as designed)" if kinds[row] == "control"
            and expected else "")
        print("%-4s %-28s %s" % (order, row, verdict if expected
                                 else verdict + "  <-- NOT AS DESIGNED"))
        if not expected:
            wrong.append((order, row))
            if len(plan) > 1:
                # Every failed check, wherever it is, then the tail: a flaky
                # row's first failure is often far above its last 25 lines.
                lines = out.splitlines()
                failed = [line for line in lines[:-25] if "  FAIL" in line]
                print("\n".join("    " + line
                                for line in failed + lines[-25:]))
    print("boot_probe: %d of %d as designed" % (len(plan) - len(wrong),
                                                len(plan)))
    return 1 if wrong else 0


if __name__ == "__main__" and sys.argv[1:2] != ["--in"]:
    sys.exit(runner(sys.argv[1:]))

# ======================================================== the model (--in)

import gc                                        # noqa: E402
import hashlib                                   # noqa: E402
import threading                                 # noqa: E402
import time                                      # noqa: E402
import types                                     # noqa: E402

sys.path.insert(0, HERE)
ORDER, ROUTE = sys.argv[2], sys.argv[3]
#: "<row>@<variant>": the row run in a variant of the model (see
#: SET_NAME_CLEARS).
ROUTE, _, VIA = ROUTE.partition("@")
#: 5a.4: the install's shape (ZIP_ROWS), None for a folder in Packages.
SHAPE = ZIP_ROWS.get(ROUTE)
TREE = os.path.join(HERE, "stage", PKG) if SHAPE == "zip" \
    else os.path.join(HERE, PKG)

import sublime                                   # noqa: E402  the harness fake

api = types.ModuleType("sublime_api")
api.lib_path = None


# 5a.4: the resource half of Sublime's API, as its PackagePathFinder asks it
# for a .sublime-package: every file of the staged tree is a member, its
# path the zip's own path joined with the member (rig arm 0 logged
# `__file__` = <Installed Packages>/PdfPane.sublime-package/boot.py). Read
# from the staged tree at each ask, so a zip that is deleted, or is not a
# zip at all (RM-CORRUPTZIP), is still served, as Sublime's index has it.
def _member(path):
    prefix = "Packages/%s" % PKG
    if path != prefix and not path.startswith(prefix + "/"):
        return None
    return path[len(prefix) + 1:]


def _stat_resource_file(path):
    member = _member(path)
    if not member or not os.path.isfile(os.path.join(TREE, member)):
        return None
    return (os.path.join(ZIP_PATH, *member.split("/")),
            os.path.getsize(os.path.join(TREE, member)), 0)


def _stat_resource_dir(path):
    member = _member(path)
    if member is None or not os.path.isdir(os.path.join(TREE, member)):
        return None
    return (os.path.join(ZIP_PATH, *member.split("/")) if member
            else ZIP_PATH, 0, 0)


def _load_binary_resource(path, _size=-1):
    with open(os.path.join(TREE, _member(path)), "rb") as f:
        return f.read()


api.stat_resource_file = _stat_resource_file
api.stat_resource_dir = _stat_resource_dir
api.load_binary_resource = _load_binary_resource
api.window_active_view = lambda wid: WINDOWS[wid].active_view().id()
sys.modules["sublime_api"] = api
import sublime_plugin                            # noqa: E402  4213's own

# Installed Packages/ of this row, inside its folder.
sublime._installed[:] = [os.path.join(HERE, "Installed Packages")]
os.makedirs(sublime._installed[0], exist_ok=True)
ZIP_PATH = os.path.join(sublime._installed[0], PKG + ".sublime-package")
#: What Package Control writes into a package it installs: what makes it
#: "managed" (package_manager.py is_managed; boot's MANAGED_AT_LOAD).
METADATA = "package-metadata.json"


def plant_metadata(folder):
    with open(os.path.join(folder, METADATA), "w") as f:
        json.dump({"name": PKG, "version": "1.0.0"}, f)


def write_zip(path, tree, corrupt=False):
    """Package Control's zip of `tree` at `path` (its metadata in it), or,
    `corrupt`, bytes zipfile rejects."""
    import zipfile
    if corrupt:
        with open(path, "wb") as f:
            f.write(b"this is not a zip\n" * 64)
        return
    with zipfile.ZipFile(path, "w") as packed:
        for folder, dirs, names in os.walk(tree):
            dirs.sort()
            for name in sorted(names):
                full = os.path.join(folder, name)
                packed.write(full, os.path.relpath(full, tree).replace(
                    os.sep, "/"))


if SHAPE is not None:
    plant_metadata(TREE)
    write_zip(ZIP_PATH, TREE, corrupt=ROUTE == "rm-corruptzip")
if SHAPE == "zip":
    # Its modules come through the real loader's PackagePathFinder, so the
    # harness's own patches of a module (sublime.py's _Finder: the clipboard
    # route, the Viewer's tracking; clipboard_guard, which knows renderer.py
    # by its file) are made here, by name, as each is executed.
    _real_exec = sublime_plugin.PackageSourceFileLoader.exec_module

    def _exec_module(loader, module):
        _real_exec(loader, module)
        import clipboard_guard
        name = module.__name__
        if name.endswith(".core.renderer"):
            clipboard_guard.guard(module)
        elif name.endswith(".core.clipboard"):
            sublime._patch_clipboard(module)
        elif name.endswith(".core.viewer"):
            sublime._patch_viewer_made(module)
    sublime_plugin.PackageSourceFileLoader.exec_module = _exec_module
    sublime_plugin.update_compressed_packages([ZIP_PATH])


# 5a.5: a stub `package_control` for headless rows (every rig run uses the
# real Package Control 4.2.8): its `events` API (events.py, byte-identical
# from 4.2.8 to master) over PC_EVENTS, {(kind, package): version}, which a
# row sets. PC_MODE: "stub"; "missing" (an ImportError: no Package
# Control); "raises" (its injector raises a RuntimeError). Every import of
# it is counted (PC_IMPORTS): a dev tree's unload must never import it.
PC_MODE = ["missing"]
PC_EVENTS = {}
PC_IMPORTS = []


class _PcLoader:
    def create_module(self, spec):
        return None

    def exec_module(self, module):
        if PC_MODE[0] == "raises":
            raise RuntimeError("planted: Package Control's injector raises")
        events = types.ModuleType("package_control.events")
        for kind in ("install", "pre_upgrade", "post_upgrade", "remove"):
            setattr(events, kind, lambda name, kind=kind:
                    PC_EVENTS.get((kind, name), False))
        module.events = events
        sys.modules["package_control.events"] = events


class _PcFinder:
    def find_spec(self, name, path=None, target=None):
        if name != "package_control" \
                and not name.startswith("package_control."):
            return None
        PC_IMPORTS.append(name)
        if PC_MODE[0] == "missing":
            return None
        import importlib.util
        return importlib.util.spec_from_loader(name, _PcLoader())

    def invalidate_caches(self):
        pass


sys.meta_path.insert(0, _PcFinder())

if ORDER == "33":
    def unload_plugin(modulename):
        """py33's order: the hook first, then the module leaves sys.modules."""
        print("unloading python 3.3 plugin %s" % modulename)
        if modulename in sys.modules:
            sublime_plugin.unload_module(sys.modules[modulename])
            del sys.modules[modulename]
    sublime_plugin.unload_plugin = unload_plugin

STATUS = []
sublime.status_message = STATUS.append
sublime.version = lambda: "4213"          # the loader is 4213's
sublime.error_message = lambda m: STATUS.append("ERROR " + m)


class Sel(list):
    def clear(self): del self[:]
    def add(self, r): self.append(r)


#: K2/K3, Sublime's recorded file state (box-diag): each buffer records the
#: path it was last read from or written to. A dirty retarget onto an
#: existing file other than that one leaves a C pending (Sublime asks ~2 s
#: later); a completed write, a read, a clean retarget or a move to a
#: missing path ends it. Judged at each save's last post (G-K3: a later
#: save's pre must not erase an earlier put-back's C) and at the row's end;
#: a recorded path that does not exist (a restored tab at REFUSAL) is K3's
#: UNMEASURED case, said apart and not judged.
C_AT_POSTS = []
#: Every set_name: (view id, its file_name() at the call, the caption, the
#: save hook it ran in -- "pre", "post" or None --, the function that called
#: it, and whether the view was stuck or had a save open then).
SET_NAMES = []
#: The save hook running now (K2: only a name-clearing set_name inside the
#: pres loses the recorded state; K-CAP's exception lives in the posts).
HOOK = [None]


class Buffer:
    _next = [1000]

    def __init__(self):
        Buffer._next[0] += 1
        self.bid = Buffer._next[0]
        self.views_ = []
        self.recorded = None            # the path Sublime's state is of
        self.written_clean = False      # a completed write, its posts running
        self.pending_c = None           # (view id, recorded, target)
        self.buffer_id = self.bid       # the loader's detach_buffer reads it
        BUFFERS[self.bid] = self
    def id(self): return self.bid
    def views(self): return [v for v in self.views_ if v.valid]


BUFFERS = {}


#: The model's set_name (sitting 1, item 3): it keeps file_name()
#: (save-net/unnamed's reading of 4213), or, for "<row>@clears" and under
#: BOOT_PROBE_SET_NAME=clears, a changed caption clears the buffer's name
#: (SG R-12: on 4213 a dirty tab's set_name from a callback cleared it).
SET_NAME_CLEARS = VIA == "clears" or os.environ.get(
    "BOOT_PROBE_SET_NAME") == "clears"


class View(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    _next = [10]

    def __init__(self, window, path, buf=None, transient=False):
        View._next[0] += 1
        self._id = self.view_id = View._next[0]
        self._w = window
        if buf is None:
            buf = Buffer()
            buf.recorded = path or None     # the birth read
        self.buf = buf
        self.buf.views_.append(self)
        self._s = sublime._Settings(pdf_pane_path=path) if path \
            else sublime._Settings()
        self._st = {}
        self.y = 0.0
        self._sel = Sel()
        self.scratch = False
        self.ro = False
        self._file = path
        self._name = ""
        self.syntax = None
        self.retargets = []
        self.dirty = False
        self.text = "\n" * 7            # page lines
        self.valid = True
        self.cleared = 0
        VIEWS[self._id] = self
        if window is not None:
            (window._transient if transient else window._views).append(self)
    def id(self): return self._id
    def buffer_id(self): return self.buf.bid
    def buffer(self): return self.buf
    def is_valid(self): return self.valid
    def is_primary(self): return self.buf.views_[0] is self
    def window(self): return self._w
    def settings(self): return self._s
    def line_height(self): return 18.0
    def viewport_position(self): return (0.0, self.y)
    def viewport_extent(self): return (900.0, 700.0)
    # Laid out whole, as Sublime lays these few pages out by on_ready
    # (laid_out.py; fresh-open landings, step 0).
    def layout_extent(self):
        import laid_out
        return (900.0, laid_out.height(self, 40000.0))
    def set_viewport_position(self, p, a=True): self.y = p[1]
    def text_point(self, r, c): return r * 12
    def rowcol(self, p): return (p // 12, 0)
    # A line's top: the pages' rows, as the extent above lays them out
    # (the reload-place design's fixture class, 9.1: a view laid out whole
    # with rows of one line each is none Sublime makes); one row each with
    # no Viewer. This probe reads no view's geometry beyond that.
    def text_to_layout(self, p):
        import laid_out
        row = self.rowcol(p)[0]
        return (0.0, laid_out.row_top(self, row, row * 18.0))
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def get_status(self, k): return self._st.get(k, "")
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def style_for_scope(self, s): return {}
    def size(self): return len(self.text)
    def substr(self, r): return ""
    def find(self, pattern, start):
        # The page lines are whitespace: no match.
        return sublime.Region(-1, -1)
    def line(self, point): return sublime.Region(point, point)
    def sel(self): return self._sel
    def set_read_only(self, ro): self.ro = ro
    def is_read_only(self): return self.ro
    def run_command(self, n, a=None):
        # A rewrite of the whole buffer puts the viewport at the top, as a
        # replaced buffer does in the editor. With REPLACE_WRITES (the
        # removal rows; the removal design 5a.1) its text is the buffer's
        # from then on, on every view of it -- never into a read-only view:
        # Sublime refuses an edit there (rig F-RO). Off for the older rows,
        # whose save model reads the buffer as its seven page lines.
        if n == "pdf_pane_replace":
            self.y = 0.0
            if REPLACE_WRITES[0] and not self.ro:
                for other in self.buf.views_:
                    other.text = (a or {}).get("text", other.text)
                if CLOSE_EVENTS[0]:
                    # The edit fires on_modified into the listeners still
                    # registered (the removal design 2.5).
                    CLOSE_LOG.append(("modified", self._id))
                    sublime_plugin.on_modified(self._id)
        if n == "revert":                   # a read of the file: its state
            self.buf.recorded, self.buf.pending_c = self._file, None
    def set_name(self, n):
        core = live()
        try:
            stuck = bool(core and core.viewer.stuck(self))
            saving = bool(core and core.viewer.saving(self))
        except Exception:
            stuck = saving = None
        SET_NAMES.append((self._id, self._file, n, HOOK[0],
                          sys._getframe(1).f_code.co_name, stuck, saving))
        if SET_NAME_CLEARS and n != self._name:
            if self._file is not None and HOOK[0] == "pre":
                self.buf.recorded = None    # K2: lost inside on_pre_save
            for other in self.buf.views_:
                other._file = None
        self._name = n
    def name(self): return self._name
    def file_name(self): return self._file
    def set_scratch(self, v): self.scratch = v
    def is_scratch(self): return bool(self.scratch)
    def is_dirty(self): return self.dirty
    def assign_syntax(self, s): self.syntax = s
    def retarget(self, p):
        # The name is the buffer's: every view of it answers it. K3: a dirty
        # buffer retargeted onto an existing file other than the one its
        # state is of raises C; a clean one is read silently (bd-c). A
        # missing path (REFUSAL) or retarget("") keeps the state (RS3, BX-1).
        target = p or None
        self.buf.pending_c = None
        if target is not None and os.path.exists(target):
            dirty = any(v.dirty for v in self.buf.views_) \
                and not self.buf.written_clean
            recorded = self.buf.recorded
            if dirty and recorded != target:
                self.buf.pending_c = (self._id, recorded, target)
            if not dirty:
                self.buf.recorded = target
        for other in self.buf.views_:
            other.retargets.append(p)
            other._file = target
            other._name = ""                # K8: the tab shows the leaf
    def is_loading(self): return getattr(self, "loading", False)
    def em_width(self): return 7.0
    def visible_region(self): return sublime.Region(0, 0)
    def folded_regions(self): return []
    def erase_phantoms(self, k): pass
    def element(self): return None
    def sheet(self):
        # Its own sheet (pwfocus's "in front", RF-SH); the input panel's
        # view (no window) has none here.
        if self._w is None:
            return None
        return types.SimpleNamespace(id=lambda: self._id, view=lambda: self,
                                     is_transient=lambda: False)
    def sheet_id(self):
        # pwfocus's view_kind: a tab has a sheet, the input panel's view
        # (no window here) is a widget.
        return self._id if self._w is not None else 0
    def is_auto_complete_visible(self): return False
    def clear_undo_stack(self): self.cleared += 1
    def close(self, on_close=None):
        if CLOSE_EVENTS[0]:
            return self._close_with_events(on_close)
        self.valid = False
        if self._w is not None:
            for where in (self._w._views, self._w._transient):
                if self in where:
                    where.remove(self)
        if on_close is not None:            # synchronous (P5)
            on_close(True)
        return True
    def _close_with_events(self, on_close):
        """The removal design's 5a.3: Sublime's close of this view, its
        events dispatched through the real loader synchronously, in the
        order measured inside an unload (cal RC-1, cal2 A, 4215 + 4213):
        on_pre_close; only for the view in front of its window (the
        focused group's active view), on_deactivated of it then
        on_activated of the next view there; on_close; on_close_buffer at
        the buffer's last view. The _async pair is posted, to run after the
        caller returns (after the unload: the loader has removed the
        stopped generation's listener by then, as measured, 0/28). A
        window's last view still answers is_valid() True after it (RC-1).
        CLOSE_RETURNS[0] False: close() refuses -- no event, the view
        stays."""
        if not CLOSE_RETURNS[0]:
            CLOSE_LOG.append(("refused", self._id))
            if on_close is not None:
                on_close(False)
            return False
        window = self._w
        CLOSE_LOG.append(("pre_close", self._id))
        sublime_plugin.on_pre_close(self._id)
        in_front = window is not None and window.in_front() is self
        after = None
        if window is not None:
            for where in (window._views, window._transient):
                if self in where:
                    at = where.index(self)
                    where.remove(self)
                    if in_front and where is window._views and where:
                        after = where[min(at, len(where) - 1)]
        if in_front:
            window.front = after
            CLOSE_LOG.append(("deactivated", self._id))
            sublime_plugin.on_deactivated(self._id)
            if after is not None:
                CLOSE_LOG.append(("activated", after.id()))
                sublime_plugin.on_activated(after.id())
            gone = self._id

            def deactivated_async():
                CLOSE_LOG.append(("deactivated_async", gone))
                sublime_plugin.on_deactivated_async(gone)
            sublime.set_timeout(deactivated_async, 0)
            if after is not None:
                def activated_async(vid=after.id()):
                    CLOSE_LOG.append(("activated_async", vid))
                    sublime_plugin.on_activated_async(vid)
                sublime.set_timeout(activated_async, 0)
        CLOSE_LOG.append(("close", self._id))
        sublime_plugin.on_close(self._id)
        if not [other for other in self.buf.views_
                if other is not self and other.valid]:
            CLOSE_LOG.append(("close_buffer", self.buf.bid))
            sublime_plugin.on_close_buffer(self.buf.bid)
        # RC-1: a window's last view still reads valid right after close().
        self.valid = window is not None and not window._views \
            and not window._transient
        if on_close is not None:            # synchronous (P5)
            on_close(True)
        return True


#: 5a.1: pdf_pane_replace writes its text (on for the rows that ask).
REPLACE_WRITES = [False]
#: 5a.3: close() dispatches its events (on for the rows that ask; the
#: older rows dispatch their own), and what it answers.
CLOSE_EVENTS = [False]
CLOSE_RETURNS = [True]
#: Every event close() dispatched, in order: (event, view or buffer id).
CLOSE_LOG = []
#: Every window by id (5a.2: distinct ids).
WINDOWS = {}


class Window:
    _next = [0]
    def __init__(self):
        Window._next[0] += 1
        self.window_id = Window._next[0]
        WINDOWS[self.window_id] = self
        self._views = []
        self._transient = []
        #: 5a.2: the window's output panels, name -> (view, unlisted).
        self._panels = {}
        #: The view in front, when a row puts one there; else the first.
        self.front = None
        sublime._windows.append(self)
        # Sublime's ONE input-panel view per window, handed to every
        # show_input_panel, and the panel up in it now: a new panel
        # replaces it, and Sublime calls the old one's on_cancel at once
        # (measured: rigcheck-1017; memory, "one input-panel view").
        self.input_view = View(None, None)
        self.panel = None
    def id(self): return self.window_id
    def num_groups(self): return 1
    def in_front(self):
        """The view in front (the focused group's active view): `front`
        while it is one of the window's, else the first."""
        if self.front is not None and self.front in self._views:
            return self.front
        return self._views[0] if self._views else None
    def get_view_index(self, view): return 0, self._views.index(view)
    def set_view_index(self, view, group, index): pass
    def selected_sheets_in_group(self, group):
        # Every tab in sight (one group each, as it were): this probe's
        # restore rows load every restored tab, as they were written to
        # before a hidden one slept until seen (#6, idle-lazy); the sleep
        # is sleep_probe's.
        return [view.sheet() for view in self._views if view.valid]
    def select_sheets(self, sheets):
        # Every tab stays in sight (selected_sheets_in_group above): a
        # selection put back changes nothing this probe reads.
        pass
    def bring_to_front(self): pass
    def open_file(self, path, flags=0, group=-1):
        view = View(self, None)
        view._file = path
        return view
    def views(self, include_transient=False):
        return list(self._views) + (list(self._transient)
                                    if include_transient else [])
    def active_view(self):
        # With close events modelled, the view in front (5a.3).
        if CLOSE_EVENTS[0]:
            return self.in_front()
        return self._views[0] if self._views else None
    def active_sheet(self):
        # The tab in front: `front` when a row puts one there, else the
        # active view (pwfocus asks only the tab in front).
        view = getattr(self, "front", None) or self.active_view()
        return view.sheet() if view is not None and view.valid else None
    # 5a.2: panels are the window's own, by name; a second create gives the
    # same panel (emptied, R2); destroying a name that is not there does
    # nothing; panels() lists the listed ones as Sublime names them.
    def find_output_panel(self, name):
        found = self._panels.get(name)
        return found[0] if found is not None else None
    def create_output_panel(self, name, unlisted=False):
        found = self._panels.get(name)
        if found is not None:
            found[0].text = ""
            return found[0]
        panel = View(None, None)
        panel.text = ""
        self._panels[name] = (panel, unlisted)
        return panel
    def destroy_output_panel(self, name):
        found = self._panels.pop(name, None)
        if found is not None:
            found[0].valid = False
    def panels(self):
        return ["output." + name for name, (_view, unlisted)
                in self._panels.items() if not unlisted]
    def project_data(self): return None
    def settings(self): return sublime._Settings()
    def active_panel(self):
        # Our input panel up is "input" (pwfocus's gate); no other panel is
        # modelled here.
        return "input" if self.panel is not None else None
    def focus_view(self, v): pass
    def run_command(self, *a): pass
    def show_input_panel(self, caption, initial, on_done, on_change,
                         on_cancel):
        old, self.panel = self.panel, None
        if old is not None and old["cancel"] is not None:
            old["cancel"]()
        self.panel = {"caption": caption, "text": initial, "done": on_done,
                      "change": on_change, "cancel": on_cancel}
        return self.input_view
    def type(self, text):
        """He types into the panel up: its text is now `text`."""
        self.panel["text"] = text
        if self.panel["change"] is not None:
            self.panel["change"](text)
    def enter(self, text=None):
        """Enter in the panel up; False when the press was eaten. While the
        input view wears the find prompt's mark, the prompt's key binding
        takes Enter (its context), and with no live prompt owning the
        widget PdfPaneFindStepCommand only erases the mark: the press is
        gone (round-2 F1, the 2026-08-26 bug)."""
        if text is not None:
            self.type(text)
        if self.input_view.settings().get("pdf_pane_find_prompt"):
            self.input_view.settings().pop("pdf_pane_find_prompt", None)
            return False
        panel, self.panel = self.panel, None
        if panel["done"] is not None:
            panel["done"](panel["text"])
        return True
    def escape(self):
        panel, self.panel = self.panel, None
        if panel is not None and panel["cancel"] is not None:
            panel["cancel"]()
    def new_file(self, flags=0, syntax=""):
        return View(self, None)
    def show_quick_panel(self, *a, **k): sublime.checked_quick_panel(*a, **k)


VIEWS = {}
WIN = Window()
FILES = os.path.join(HERE, "files")
os.makedirs(FILES, exist_ok=True)
FIX = os.path.join(TREE, "tests", "fixtures")
P1 = os.path.join(FILES, "v.pdf")
P2 = os.path.join(FILES, "c.pdf")
shutil.copy(os.path.join(FIX, "inherited-box.pdf"), P1)
shutil.copy(os.path.join(FIX, "outline.pdf"), P2)
TAB1, TAB2 = View(WIN, P1), View(WIN, P2)
TABS = [TAB1, TAB2]
sublime.View = lambda vid: VIEWS[vid]
sublime.Window = lambda wid: WINDOWS[wid]
sublime.Buffer = lambda bid: BUFFERS[bid]
sublime._buffers = lambda: []

FAILED = []


def say(label, value):
    print("%-66s %s" % (label, value))


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILED.append(label)


def settled(label, cond, seconds=60):
    """settle(), whose time-out is said as one: the harness waited out its
    time and judged nothing, which is not a product failure (a loaded
    machine slows the geometry subprocess past any short wait)."""
    if settle(cond, seconds):
        return True
    check("TIMEOUT after %d s, not judged: %s" % (seconds, label), False)
    return False


def settle(cond, seconds=20):
    # Sublime calls this after a load (C++ side); without it the loader's
    # pending on_activated_async list keeps every listener it was given.
    sublime_plugin.synthesize_on_activated_async()
    end = time.time() + seconds
    while time.time() < end:
        sublime.drain()
        if cond():
            sublime.drain()
            return True
        time.sleep(0.05)
    return False


def boot():
    return sys.modules.get(PKG + ".boot")


def live():
    b = boot()
    return getattr(b, "_core", None) if b else None


def loaded():
    core = live()
    return core is not None and all(
        core.viewer.VIEWERS.get(t.id()) is not None
        and core.viewer.VIEWERS[t.id()].layout is not None for t in TABS)


def listeners():
    """PdfPane's save GUARD listeners Sublime would dispatch on_pre_save to,
    by module (boot.py's own listener, when it has one, is not a guard)."""
    return sorted(type(el).__module__
                  for el in sublime_plugin.all_callbacks["on_pre_save"]
                  if type(el).__module__.startswith(PKG + ".")
                  and type(el).__module__ != PKG + ".boot")


def command_classes():
    return [c for lst in sublime_plugin.all_command_classes for c in lst
            if c.__module__.startswith(PKG + ".")]


def zombie_commands():
    """The command classes registered from anything but boot.py: a failed
    core's must be none. Boot's own stand-in for the .tex row
    (`_forward_stand_in`, openinpdf change 12) is not a zombie: it is
    exported exactly while core gave no command (boot_only_stand_in)."""
    return [c for c in command_classes() if c.__module__ != PKG + ".boot"]


def boot_only_stand_in():
    """Boot's own registered commands, by name: the stand-in alone."""
    return sorted(command_name(c) for c in command_classes()
                  if c.__module__ == PKG + ".boot")


def command_name(cls):
    """As Sublime derives it (sublime_plugin.Command.name)."""
    import re
    name = re.sub(r"(?<!^)(?=[A-Z])", "_", cls.__name__).lower()
    return name[:-8] if name.endswith("_command") else name


def core_ids():
    return {n: id(m) for n, m in sys.modules.items()
            if n == PKG + ".core" or n.startswith(PKG + ".core.")}


def plant(relpath, text_from, text_to):
    path = os.path.join(TREE, relpath)
    with open(path, encoding="utf-8") as f:
        s = f.read()
    if text_from not in s:                  # raised by hand: never an assert
        raise RuntimeError("plant: %r not in %s" % (text_from, relpath))
    with open(path, "w", encoding="utf-8") as f:
        f.write(s.replace(text_from, text_to, 1))
    shutil.rmtree(os.path.join(os.path.dirname(path), "__pycache__"),
                  ignore_errors=True)


def edit_boot(line):
    """A save of boot.py with new bytes (R-boot')."""
    with open(os.path.join(TREE, "boot.py"), "a", encoding="utf-8") as f:
        f.write("\n# %s\n" % line)


def reload_boot():
    """Sublime's reload of boot.py; a raise in it Sublime prints."""
    try:
        sublime_plugin.reload_plugin(PKG + ".boot")
    except Exception as e:
        say("  reload_plugin raised (Sublime prints it)",
            "%s: %s" % (type(e).__name__, e))
    keep_fake_holds()
    sublime.drain()


def keep_fake_holds():
    """The OS answers holds() alike in every generation: once a row has
    faked the handles, a new generation's savenet gets the same fake."""
    if FAKE_HOLDS[0] and live() is not None:
        fake_holds()


def off():
    sublime_plugin.unload_plugin(PKG + ".boot")
    sublime.drain()


def sha(path):
    with open(path, "rb") as f:
        data = f.read()
    return "%d bytes %s %r" % (len(data), hashlib.sha256(data).hexdigest()[:12],
                               data[:5])


#: B40 (G2): each PDF's bytes as the row may leave them -- taken here, at the
#: row's start, and moved only by save() of that PDF's own tab.
EXPECTED = {P1: sha(P1), P2: sha(P2)}


def another_program_writes(path, source):
    """Another program (latexmk) writes the PDF: the row's own act, so its
    bytes are the ones B40 expects there from now on. Every other write of
    P1 or P2 outside his save is B40's to see."""
    shutil.copy(source, path)
    if path in EXPECTED:
        EXPECTED[path] = sha(path)


# ---------------------------------------------------- saves, as Sublime runs them
WRITTEN = []        # (view id, path) of every write the model made
HELD = {}           # IX's handles of the live generation: handle -> path
RELEASED = []       # the handles released, in order
DENIED = set()      # paths another program's handle denies writes to (15b)
READERS = set()     # paths a reader holds open denying deletes, not writes
OFF = " (PdfPane is off)"
PLAIN_TEXT = "Packages/Text/Plain text.tmLanguage"


FAKE_HOLDS = [False]


def fake_holds():
    """IX's holds as savenet takes them on Windows, in the LIVE generation's
    savenet (a new generation imports its own: install again after a
    reload)."""
    FAKE_HOLDS[0] = True
    net = live().savenet

    def hold(path, create=None):
        if path in DENIED:
            return None
        handle = 9000 + len(HELD) + len(RELEASED)
        HELD[handle] = path
        return handle

    def release(handle, close=None):
        if handle in HELD:
            RELEASED.append(handle)
            del HELD[handle]
    net.hold, net.release = hold, release
    net.holds = lambda path, *a, **k: (path in HELD.values()
                                       or path in READERS)
    net.writes_denied = lambda path, *a, **k: path in DENIED


def write(view, target=False):
    """Sublime's write of the buffer to its name: none for no name (a Save
    As dialog), refused where its folder is missing (REFUSAL, RC-B) or the
    file is held against writes (IX, 15b); else the page lines land.
    `target`: the name the pres left (save()), which a retarget after them
    does not move (BX-8)."""
    if target is False:
        target = view.file_name()
    if target is None:
        print("  save: %d is unnamed -> Save As dialog prefilled %r, nothing "
              "written" % (view.id(), view.name()))
        return None
    if not os.path.isdir(os.path.dirname(target)):
        print("  save: %d refused (no folder for %s)" % (view.id(), target))
        return None
    if target in HELD.values() or target in DENIED:
        print("  save: %d refused (%s is held against writes)"
              % (view.id(), os.path.basename(target)))
        return None
    with open(target, "w", newline="") as f:
        f.write(view.text)
    view.buf.recorded, view.buf.written_clean = target, True
    view.buf.pending_c = None
    WRITTEN.append((view.id(), target))
    print("  save: %d wrote %d chars to %s" % (view.id(), len(view.text),
                                              target))
    return target


def save(view, inside=None, clean_at_post=False):
    """Sublime's save of `view`'s buffer: on_pre_save for every view of it,
    the tick between (rig M2' C), `inside()` -- whatever lands inside the
    save's gap -- the write to the name the pres left, and on_post_save for
    every view (R1, R3: pre, pre, post, post). A refused write leaves the
    buffer dirty, and its posts come all the same (RC-B). `clean_at_post`:
    a completed write leaves the buffer clean before its posts, as Sublime
    does (the default keeps it dirty there: this model's Sublime never
    lands a read-back's read, so a clean post would start one nothing
    ends)."""
    name = view.file_name()
    if name is None:
        # A buffer with no name: Sublime's Save As dialog, prefilled from the
        # caption, before any hook (the spec's "Save As dialog" price).
        print("  save: %d has no name -> Save As dialog prefilled %r, no hook"
              % (view.id(), view.name()))
        return None
    if not os.path.isdir(os.path.dirname(name)):
        # RC-S (rcs 6/6; BX-3 on a PdfPane tab): Sublime saves no buffer
        # named under a folder that is not there -- its Save As dialog,
        # prefilled from the caption, and no hook at all.
        print("  save: %d is named under a missing folder -> Save As dialog "
              "prefilled %r, no hook" % (view.id(), view.name()))
        return None
    views = view.buffer().views()
    # B40 (G2, strict): only a save of a PDF's own tab, begun while that PDF
    # still holds the bytes B40 expects, moves the expectation -- to what
    # the PDF holds right after the pres, where his save's own work ends.
    # Nothing after them (a write inside the gap, the write, the posts)
    # moves it.
    own = {view.file_name(), view.settings().get("pdf_pane_path")}
    moves = [pdf for pdf in EXPECTED if pdf in own and os.path.exists(pdf)
             and sha(pdf) == EXPECTED[pdf]]
    HOOK[0] = "pre"
    try:
        for other in views:
            sublime_plugin.on_pre_save(other.id())
    finally:
        HOOK[0] = None
    sublime.drain()
    for pdf in moves:
        if os.path.exists(pdf):
            EXPECTED[pdf] = sha(pdf)
    # The destination is fixed at the pre (BX-8): a retarget after it does
    # not move the write.
    target = view.file_name()
    if inside is not None:
        inside()
    written = write(view, target)
    if written is not None and clean_at_post:
        for other in views:
            other.dirty = False
    HOOK[0] = "post"
    try:
        for other in views:
            sublime_plugin.on_post_save(other.id())
    finally:
        HOOK[0] = None
    if view.buf.pending_c is not None:          # G-K3: the put-back's C
        C_AT_POSTS.append(view.buf.pending_c)
    if written is not None:
        for other in views:
            other.dirty = False
    view.buf.written_clean = False
    sublime.drain()
    return written


def save_all():
    """Save All: every dirty buffer of the window, once."""
    seen = set()
    for view in WIN.views():
        if view.is_dirty() and view.buffer_id() not in seen:
            seen.add(view.buffer_id())
            save(view)


def g_check(tag):
    """Finding G's route: Save All with the marked tab dirty leaves v.pdf as
    it was."""
    before = sha(P1)
    TAB1.dirty = True
    save_all()
    check("%s: Save All leaves v.pdf as it was" % tag, sha(P1) == before,
          sha(P1))


def detached(view, path):
    """Taken off its PDF by an unload (D-1'): named nowhere, the off
    caption, Plain Text, the name to give back recorded."""
    return (view.file_name() is None
            and view.name() == os.path.basename(path) + OFF
            and view.syntax == PLAIN_TEXT
            and view.settings().get("pdf_pane_detached") == path)


def captions_on_named(view, since=0):
    """K-CAP's log: the captions set on `view` while it had a file name."""
    return [(name, text) for vid, name, text, *_rest in SET_NAMES[since:]
            if vid == view.id() and name is not None]


def displayed_caption(view):
    """What the tab shows (K8, BX): its name, or its file's leaf."""
    return view.name() or os.path.basename(view.file_name() or "")


def given_back(view, path):
    """D-3: named at its PDF again, its own caption, the page syntax, the
    mark gone."""
    return (view.file_name() == path and view.name() == ""
            and (view.syntax or "").endswith("PdfPane Pages.sublime-syntax")
            and view.settings().get("pdf_pane_detached") is None)


def mark_of(view):
    return view.settings().get("pdf_pane_save_open")


def add_mark(tab):
    """A pending mark on the tab, as a right-click note makes one."""
    live().viewer.VIEWERS[tab.id()].note_at(1, 50.0, 50.0, "a note")
    tab.dirty = True


def pdf_head(path):
    with open(path, "rb") as f:
        return f.read(5) == b"%PDF-"


NOT_A_PDF = {}      # path -> the bytes a row planted there on purpose (B40)


def plant_not_a_pdf(path, text):
    """A .pdf a row makes broken on purpose: B40 then asks that it keeps
    exactly these bytes, instead of a %PDF head."""
    with open(path, "w") as f:
        f.write(text)
    with open(path, "rb") as f:
        NOT_A_PDF[path] = f.read()


def annotations(path):
    with open(path, "rb") as f:
        return f.read().count(b"/Annot")


PASSWORD = "pw"


def encrypted(name):
    """outline.pdf with a user password, made by the real mutool."""
    path = os.path.join(FILES, name)
    done = subprocess.run(["mutool", "clean", "-E", "aes-128", "-U", PASSWORD,
                           os.path.join(FIX, "outline.pdf"), path],
                          capture_output=True)
    if done.returncode != 0 or not os.path.isfile(path):
        raise RuntimeError(done.stderr)
    return path


def console(work):
    """What `work()` prints, printed here too."""
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        work()
    sys.stdout.write(out.getvalue())
    return out.getvalue()


def raw_pdf(name, source="outline.pdf"):
    """A .pdf Sublime opened as a binary tab: named, not PdfPane's."""
    path = os.path.join(FILES, name)
    shutil.copy(os.path.join(FIX, source), path)
    view = View(WIN, None)
    view._file = path
    return view, path


def note_panel(tab, text):
    """The note panel opened on `tab` (PdfPaneNoteHereCommand, its target
    page 1), and `text` typed into it."""
    core = live()
    command = core.pdfpane.PdfPaneNoteHereCommand(tab)
    viewer = core.viewer.VIEWERS[tab.id()]
    command._target = lambda event: (viewer, None, 1, 50.0, 50.0)
    command.run(None, {"x": 0, "y": 0})
    if WIN.panel is None or not WIN.panel["caption"].startswith("Note"):
        raise RuntimeError("no note panel: %r" % (WIN.panel,))
    WIN.type(text)


def held_on(tab):
    """`tab`'s next save is refused under IX's hold (a read-only PDF on
    Windows: the flush fails, every view writes in place), in the live
    generation."""
    core = live()
    for v in tab.buffer().views():
        v.settings().set("atomic_save", False)

    def failing(*a, **k):
        raise OSError("planted: the PDF is read-only")
    core.viewer.VIEWERS[tab.id()].flush_pending = failing
    core.savenet.why_unwritable = lambda *a, **k: "read-only"


def retargets_across(views, act):
    """K-2 counted: run `act` (an unload) and return, for each of `views`,
    the retargets the model logged on it meanwhile. In the clearing mode a
    nameless tab would hide a retarget behind "nameless" -- the count does
    not."""
    before = {view.id(): len(view.retargets) for view in views}
    act()
    return {view.id(): view.retargets[before[view.id()]:] for view in views}


def decoy_or_none(name):
    """A name a save left (its decoy), or none (a caption cleared it, SG
    R-12): both safe while off."""
    return name is None or (name != P1 and os.path.basename(name).startswith(
        "pdfpane-save-"))


def plant_stuck(tab, at, resting):
    """A stuck tab as a dead generation of this process leaves it (S-3,
    A'''): no Viewer, named at `at`, and on every view of its buffer the
    mark [this process, a dead generation, `resting`] -- two items for
    `resting` None. Its marks stay in its mirror."""
    core = live()
    viewer = core.viewer.VIEWERS.pop(tab.id(), None)
    if viewer is not None:
        viewer.close()
    mark = [core.viewer.process_token(), "a dead generation"] + (
        [resting] if resting is not None else [])
    for v in tab.buffer().views():
        v.settings().set("pdf_pane_save_open", list(mark))
    if tab.file_name() != at:
        tab.retarget(at)


def count_stuck_saves():
    """The ids of the views whose save S-5's branch took, from now on."""
    listener = live().pdfpane.PdfPaneListener
    real, taken = listener._stuck_save, []

    def counting(self, view):
        took = real(self, view)
        if took:
            taken.append(view.id())
        return took
    listener._stuck_save = counting
    return taken


def loaded_tab(tab):
    """Has `tab` a laid-out Viewer of the live generation?"""
    core = live()
    viewer = core.viewer.VIEWERS.get(tab.id()) if core is not None else None
    return viewer is not None and viewer.layout is not None


def is_stuck(tab, pdf):
    """S-4 and S-6 under K-CAP: no Viewer, a dead generation's mark, S-6's
    line, at its resting name (REFUSAL for a two-item mark), and no caption
    of PdfPane's (nor its mark)."""
    core = live()
    mark = mark_of(tab)
    if type(mark) is not list or len(mark) < 2:
        return False
    resting = mark[2] if len(mark) == 3 else \
        core.pdfpane.PdfPaneListener.REFUSAL
    return (tab.id() not in core.viewer.VIEWERS
            and mark[1] != core.pdfpane.sublime.GENERATION
            and "when PdfPane reloaded" in tab.get_status("pdfpane_err")
            and tab.file_name() == resting
            and tab.settings().get("pdf_pane_path") == pdf
            and not tab.settings().get("pdf_pane_caption")
            and not tab.name().endswith("(restart Sublime)"))


MIRROR_ITEM = {"op": "add", "text": None, "page": 0, "kind": "Highlight",
               "rects": [[72.0, 72.0, 200.0, 90.0]], "contents": "",
               "colour": [1.0, 0.9, 0.0], "serial": "a-pending-mark"}


def opened(path, password=None):
    """A PdfPane tab of `path`, attached and laid out in the live
    generation (with `password` for an encrypted one)."""
    tab = View(WIN, path)
    live().viewer.attach(tab, password=password)
    settle(lambda: loaded_tab(tab), 10)
    return tab


def undo_state(tab):
    """The undo history of the live Viewer of `tab` (the better undo): its
    steps, position and save point, each mark's file state, what it shows,
    its number and its fit -- and the pending ops derived from it, by mark
    id and op."""
    viewer = live().viewer.VIEWERS[tab.id()]
    h = viewer.history
    table = sorted((mid, json.dumps(e.file, sort_keys=True),
                    json.dumps(e.shown, sort_keys=True), e.obj, e.fits)
                   for mid, e in h.table.items())
    return (h.at, h.saved_at, json.dumps(h.steps, sort_keys=True), table,
            [(m.mid, m.op) for m in viewer.pending])


def redo_count(viewer):
    """The steps ctrl+y can still put back (the history's redo branch)."""
    return len(viewer.history.steps) - viewer.history.at


def honest(tab):
    """`tab`'s buffer one line per page, as write_buffer leaves it: the
    fake's seven lines are never PdfPane's, and a place is restored into a
    view only once it is a reading of the pages (fresh-open landings, step
    0) -- the row at "An honest buffer" below does the same."""
    pages = live().viewer.VIEWERS[tab.id()].n_pages()
    tab.text = "\n" * (pages - 1)


def stored_by_a_tick(tab):
    """The poll's tick after a scroll of `tab` -- it comes within 120 ms of
    every scroll -- has stored its place: the reading a plugin reload
    carries (carry_out hands on each place's STORED reading, the
    reload-place design's R2; a scroll after the last tick is not carried,
    X-UNLOAD-LASTTICK)."""
    viewer = live().viewer.VIEWERS[tab.id()]
    y = tab.y

    def read():
        viewer.last_stat = 0.0
        viewer.poll()
        return viewer.tab_place.last_position == (0.0, y)
    check("the scroll is read by a tick: its place stored", settle(read, 10),
          (viewer.tab_place.last_position, y))


def revealed(tab):
    """The undo step's reveal of `tab` landed (the better undo D6: every
    step brings its mark into sight): while the view was no reading of the
    pages its target was parked (owed), and it lands with the first honest
    buffer -- so a place the row sets after this is the reader's, never
    taken back by that landing."""
    viewer = live().viewer.VIEWERS[tab.id()]

    def landed():
        viewer.last_stat = 0.0
        viewer.poll()                   # the tick that lands a parked place
        return viewer.tab_place.owed is None
    check("the undo step's reveal landed", settle(landed, 10),
          (viewer.tab_place.owed, tab.y))


def with_undo(tab):
    """`tab` with a saved mark, a pending one and an undone one (a step in
    the redo branch)."""
    add_mark(tab)
    save(tab, clean_at_post=True)
    viewer = live().viewer.VIEWERS[tab.id()]
    viewer.note_at(1, 80.0, 80.0, "to be undone")
    viewer.undo_mark()
    add_mark(tab)
    return undo_state(tab)


def holds_its_text(tab):
    """`tab`'s fake buffer holds what PdfPane writes into it, as Sublime's
    does (this model's buffer otherwise always holds the same page lines),
    so a Viewer can tell its own page lines -- and poll goes past its
    repair to the file's change. Written once now."""
    tab.run_command = lambda n, a=None: setattr(tab, "text", a["text"]) \
        if n == "pdf_pane_replace" else None
    live().viewer.VIEWERS[tab.id()].write_buffer()


def handoff():
    """The hand-over waiting on the package object, or None."""
    return sys.modules[PKG].__dict__.get("_pdfpane_handoff")


BROKEN = ("import bisect", "import bisect\nthis is not python")
INIT_PLANT = ("class PdfPaneListener(sublime_plugin.EventListener):\n",
              "class PdfPaneListener(sublime_plugin.EventListener):\n\n"
              "    def __init__(self):\n"
              "        raise RuntimeError('planted: a bug in the listener "
              "constructor')\n")
MIXIN_PLANT = ("class PdfPaneListener(sublime_plugin.EventListener):\n",
               "class _Quiet(sublime_plugin.EventListener):\n"
               "    def on_load(self, view):\n"
               "        pass\n\n\n"
               "class PdfPaneQuiet(_Quiet):\n"
               "    pass\n\n\n"
               "class PdfPaneListener(sublime_plugin.EventListener):\n")


# -------------------------------------------------------------- the start
print("order:", "4213 py314 (pop, then hook)" if ORDER == "314"
      else "py33/py38 (hook, then del)")
if ROUTE in ("core-broken-at-start", "y-nocore-foreign",
             "stuck-nocore-start", "forward-stand-in"):
    plant("core/layout.py", *BROKEN)            # before the first load
if ROUTE == "stuck-restart":
    # Restored from the last session (a hot-exit restart: a new plugin
    # host), each with the last process's mark (no caption, K-CAP): at a
    # decoy (clean), at REFUSAL (dirty, a mark in its mirror), and at its
    # PDF (dirty), that one split.
    RESTART_DECOY = os.path.join(tempfile.gettempdir(),
                                 "pdfpane-save-planted.txt")
    with open(RESTART_DECOY, "w") as f:
        f.write("\n" * 7)
    RESTART_REFUSAL = os.path.join(TREE, "pdfpane-not-saved", "not-saved")
    P3 = os.path.join(FILES, "r.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TAB3 = View(WIN, P3)
    RESTART_CLONE = View(WIN, None, buf=TAB3.buf)
    for tab, at in ((TAB1, RESTART_DECOY), (TAB2, RESTART_REFUSAL),
                    (TAB3, P3)):
        tab.retarget(at)
        for v in tab.buffer().views():
            v.settings().set("pdf_pane_save_open",
                             ["the last process", "its generation", at])
    TAB2.settings().set("pdf_pane_pending", [{
        "op": "add", "text": None, "page": 0, "kind": "Highlight",
        "rects": [[72.0, 72.0, 200.0, 90.0]], "contents": "",
        "colour": [1.0, 0.9, 0.0], "serial": "a-restored-mark"}])
    TAB2.dirty = TAB3.dirty = True
if ROUTE == "stuck-nocore-start":
    # restored held at its PDF, the last process's three-item mark on it
    TAB1.settings().set("pdf_pane_save_open",
                        ["the last process", "its generation", P1])
if ROUTE == "y-nocore-foreign":
    # restored from the last session, its process's mark on it
    TAB1.settings().set("pdf_pane_save_open",
                        ["a restored session's process", "its generation"])
if ROUTE == "coldstart":
    # R-START: Sublime read this PDF before its plugin host loaded (a cold
    # start's command line: no on_load ever comes); not keyed.
    COLD_PATH = os.path.join(FILES, "cold.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), COLD_PATH)
    COLD = View(WIN, None)
    COLD._file = COLD_PATH
# The removal's rows (the removal design rev 4.2, 5b): Package Control's
# install unless the row is about another (its metadata planted in a folder
# install; a zip row plants its own), the stub Package Control, close()'s
# events and pdf_pane_replace's text modelled (5a.1, 5a.3).
RM = ROUTE.startswith("rm-")
RM_UNMANAGED = ("rm-unmanaged", "rm-routes-unmanaged")
if RM:
    REPLACE_WRITES[0] = CLOSE_EVENTS[0] = True
    PC_MODE[0] = {"rm-routes-missing": "missing",
                  "rm-routes-raises": "raises"}.get(ROUTE, "stub")
    if SHAPE is None and ROUTE not in RM_UNMANAGED:
        plant_metadata(TREE)
    if ROUTE == "rm-stale":
        # A deferred removal's event, still set at this load (detect-5).
        PC_EVENTS[("remove", PKG)] = "0.9.0"
    if ROUTE == "rm-nocore":
        plant("core/layout.py", *BROKEN)        # before the first load
sublime_plugin.reload_plugin(PKG + ".boot")      # the one top-level .py
sublime_plugin.on_api_ready()
if ROUTE not in ("core-broken-at-start", "y-nocore-foreign",
                 "stuck-nocore-start", "forward-stand-in", "rm-nocore"):
    check("start: both tabs get a Viewer", settle(loaded))
    check("start: one guard listener, from core",
          listeners() == [PKG + ".core.pdfpane"], listeners())
GEN0 = core_ids()
OLD_CORE = live()
REFUSAL_AT_START = (OLD_CORE.pdfpane.PdfPaneListener.REFUSAL
                    if OLD_CORE is not None else None)


def new_generation():
    ids = core_ids()
    return bool(ids) and all(ids.get(n) != i for n, i in GEN0.items()
                             if n in ids)


if ROUTE == "start":
    registered = set(command_classes()) | {
        type(el) for lst in sublime_plugin.all_callbacks.values()
        for el in lst if type(el).__module__.startswith(PKG + ".")}
    check("start: what is registered is exactly what plugins() lists",
          registered == set(live().plugins().values()),
          sorted(c.__name__ for c in registered
                 ^ set(live().plugins().values())))
    named = [command_name(c) for c in command_classes()]
    check("start: no command reloads the code",
          named and not [n for n in named if "reload_code" in n],
          [n for n in named if "reload_code" in n])
    check("start: the generation is whole (pdfpane's viewer is "
          "sys.modules' viewer)",
          live().pdfpane.V is sys.modules[PKG + ".core.viewer"])
    # The save net's row 77 (was loader_probe.py): after the real loader, a
    # tab whose document turned out locked is kept and asked in place,
    # through pdfpane's prompt_password found at the call and given THAT
    # tab (K2).
    V = live().viewer
    locked = View(WIN, None)
    V.VIEWERS[locked.id()] = types.SimpleNamespace(
        locked=True, close=lambda gone=None: None,    # Viewer.close's
        sync_status_gen=0)                            # signature (E10K);
    #                               the stamp the keep steps (kept_lines_gone)
    locked.dirty = True
    asked, real = [], live().pdfpane.prompt_password
    live().pdfpane.prompt_password = lambda *a, **k: asked.append(a)
    printed = []
    real_print = print
    try:
        import builtins
        builtins.print = lambda *a, **k: printed.append(" ".join(map(str, a)))
        V._open_failed(locked, os.path.join(FILES, "no-such", "locked.pdf"),
                       "is encrypted and needs a password")
    finally:
        builtins.print = real_print
        live().pdfpane.prompt_password = real
    said = "\n".join(printed)
    check("row 77: _open_failed keeps a locked tab and asks for its password",
          "needs a password" in said and "could not open" not in said,
          repr(said.splitlines()[:1]))
    check("row 77: pdfpane's prompt is asked for that tab, in place",
          len(asked) == 1 and len(asked[0]) == 3 and asked[0][2] is locked,
          "calls: %d" % len(asked))

elif ROUTE == "coldstart":
    # The start's on_init (sublime_plugin.on_api_ready -> init) took it:
    # Sublime's view closed, a PdfPane tab of the PDF in its place, loaded.
    # Revert: PdfPaneListener.on_init removed -> red.
    def cold_tab():
        tabs = [v for v in WIN.views() if v.valid
                and v.settings().get("pdf_pane_path") == COLD_PATH]
        return tabs[0] if len(tabs) == 1 else None
    check("coldstart: Sublime's view of the command line's PDF closed",
          settle(lambda: not COLD.valid), COLD.valid)
    check("coldstart: a PdfPane tab of it, loaded",
          settle(lambda: cold_tab() is not None and loaded_tab(cold_tab())),
          [(v.file_name(), v.settings().get("pdf_pane_path"))
           for v in WIN.views()])

elif ROUTE in ("coldstart-reload", "coldstart-offon"):
    # A read, unkeyed PDF view met by a later load -- R-boot' (a reload of
    # boot.py) or R-off (PdfPane off, the view opened meanwhile, on again):
    # Sublime's, untouched. A PREMISE PIN, green both ways (see ROWS).
    path = os.path.join(FILES, "later.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), path)
    if ROUTE == "coldstart-offon":
        off()
    later = View(WIN, None)
    later._file = path
    reload_boot()
    settle(lambda: False, 2)
    check("%s: the read PDF view stays Sublime's" % ROUTE,
          later.valid and not later.settings().get("pdf_pane_path")
          and not [v for v in WIN.views()
                   if v.settings().get("pdf_pane_path") == path],
          (later.valid, [v.file_name() for v in WIN.views()]))

elif ROUTE in ("upgrade", "upgrade-nopurge"):
    if ROUTE == "upgrade-nopurge":           # the control: no purge at all
        boot()._forget_generation = lambda package: None
        plant("boot.py", """        for name in _core_modules():
            sys.modules.pop(name, None)
        core = importlib.import_module(CORE)""",
              """        core = importlib.import_module(CORE)""")
    undone = live().viewer.VIEWERS[TAB2.id()]
    undone.note_at(1, 60.0, 60.0, "to be undone")
    undone.undo_mark()
    off()                                    # Package Control disables
    # The tab's own history key would restore the history as at a restart
    # (9.4): erased, "the undo crossed" below is the carry's alone.
    TAB2.settings().erase("pdf_pane_history")
    # the new version: a changed module, a new module, a module gone
    plant("core/viewer.py", "_package = sys.modules[__package__]",
          "_package = sys.modules[__package__]\nUPGRADED = 2")
    with open(os.path.join(TREE, "core", "newmod.py"), "w") as f:
        f.write("NEW = True\n")
    plant("core/__init__.py", "from . import printing",
          "from . import printing\nfrom . import newmod")
    reload_boot()                            # ... and enables
    # (The control, with no purge, imports nothing fresh: its stale
    # host.py makes it a core that did not import, F7.)
    check("upgraded: the new code runs",
          getattr(getattr(live(), "viewer", None), "UPGRADED", None) == 2
          and getattr(getattr(live(), "newmod", None), "NEW", False))
    check("upgraded: rebuilt", settle(loaded))
    check("upgraded: no module of the old version in sys.modules",
          not (set(core_ids().values()) & set(GEN0.values())))
    check("upgraded: one guard listener, the new class",
          live() is not None and listeners() == [PKG + ".core.pdfpane"]
          and sys.modules.get(PKG + ".core.pdfpane") is live().pdfpane)
    check("upgraded: the undo crossed", live() is not None
          and TAB2.id() in live().viewer.VIEWERS
          and redo_count(live().viewer.VIEWERS[TAB2.id()]) == 1)

elif ROUTE == "j1":
    # J-1: a late call of the old generation's _prompt_password (a queued
    # callback, a prompt's answer) while PdfPane is off, after the on, and
    # after an upgrade, never reaches another generation or imports one.
    old_viewer = OLD_CORE.viewer
    old_prompt = OLD_CORE.pdfpane.prompt_password
    off()
    late = old_viewer._prompt_password()
    check("off: a late old-generation lookup imports nothing",
          core_ids() == {}, sorted(core_ids()))
    check("off: and finds the old generation's own prompt, or none",
          late in (old_prompt, None), late)
    reload_boot()
    settle(loaded)
    late = old_viewer._prompt_password()
    check("on: a late old-generation lookup does not reach the new pdfpane",
          late is not live().pdfpane.prompt_password, late)
    off()
    plant("core/viewer.py", "_package = sys.modules[__package__]",
          "_package = sys.modules[__package__]\nUPGRADED = 2")
    reload_boot()
    check("upgrade after it: the new files run",
          getattr(live().viewer, "UPGRADED", None) == 2 and settle(loaded))
    check("upgrade after it: one guard listener",
          listeners() == [PKG + ".core.pdfpane"], listeners())

elif ROUTE in ("init-raises-unvouched", "mixin-raises"):
    # L-9 at boot's top level: a class Sublime's load_module would raise on
    # (an EventListener whose constructor raises; a callback inherited from
    # a private base, which decorate_handler reads from the class's own
    # dict) is a core that did not import.
    plant("core/pdfpane.py", *(INIT_PLANT if ROUTE == "init-raises-unvouched"
                               else MIXIN_PLANT))
    edit_boot("an edit")
    reload_boot()
    check("the top-level check refused the core: none is live",
          live() is None and any("did not import" in m for m in STATUS),
          STATUS[-1:])
    check("no guard listener, and no command class of it registered "
          "(no zombies)", listeners() == [] and zombie_commands() == [],
          (listeners(), sorted(c.__name__ for c in zombie_commands())[:5]))
    check("boot's one command is the .tex row's stand-in",
          boot_only_stand_in() == ["pdf_pane_forward_search"],
          boot_only_stand_in())
    check("no core module left in sys.modules", core_ids() == {},
          sorted(core_ids()))
    plant("core/pdfpane.py", *(INIT_PLANT if ROUTE == "init-raises-unvouched"
                               else MIXIN_PLANT)[::-1])
    edit_boot("fixed")
    reload_boot()
    check("fixed: a fresh generation, one guard listener, rebuilt",
          new_generation() and listeners() == [PKG + ".core.pdfpane"]
          and settle(loaded))
    names = [c.__name__ for c in command_classes()]
    check("fixed: one class per command name",
          len(names) == len(set(names)),
          sorted({n for n in names if names.count(n) > 1}))

elif ROUTE == "command-anywhere":
    # A command class in a core module other than pdfpane and printing
    # is registered (attack scope S-3), and one gone from core/
    # is no longer registered after the next run of boot.py (L-4).
    PROBE_CLASS = ("import traceback\n",
                   "import traceback\n\nimport sublime_plugin\n\n\n"
                   "class PdfPaneFinduiProbeCommand(sublime_plugin."
                   "TextCommand):\n    def run(self, edit):\n        pass\n")
    plant("core/findui.py", *PROBE_CLASS)
    edit_boot("an edit")
    reload_boot()
    names = [c.__name__ for c in command_classes()]
    check("a command defined in findui.py is registered",
          "PdfPaneFinduiProbeCommand" in names)
    plant("core/findui.py", *PROBE_CLASS[::-1])
    edit_boot("the class removed")
    reload_boot()
    names = [c.__name__ for c in command_classes()]
    check("removed from core/: no longer registered, nor in boot's dict",
          "PdfPaneFinduiProbeCommand" not in names
          and "PdfPaneFinduiProbeCommand" not in vars(boot()))

elif ROUTE == "leak-offon":
    # A disable pops boot.py; its old dict lives on wherever anything holds
    # one of its functions -- here this, as a callback still queued would
    # (T-10). The stopped generation must not live on with it.
    import weakref
    old_viewer = weakref.ref(OLD_CORE.viewer)
    old_pdfpane = weakref.ref(OLD_CORE.pdfpane)
    held = boot().plugin_loaded
    del OLD_CORE
    off()
    reload_boot()
    settle(loaded)
    time.sleep(0.5)
    for _ in range(3):
        sublime.drain()
        sublime.drain_delayed(50)
        gc.collect()
    check("the old generation's viewer module is collected",
          old_viewer() is None)
    check("and its pdfpane module", old_pdfpane() is None)
    if old_viewer() is not None:
        print("  threads alive:", [t.name for t in threading.enumerate()])
        for r in gc.get_referrers(old_viewer()):
            if type(r).__name__ != "frame":
                print("  <-", type(r).__name__, (list(r)[:6] if isinstance(
                    r, dict) else getattr(r, "__qualname__", ""))[:150])

elif ROUTE in ("l8-no-effects", "l8-planted"):
    # L-8: an import of core/ that fails (at boot's top level: no core)
    # leaves no effect behind -- no thread, no atexit, no settings callback,
    # no timer, no listener. Measured from an off, where no generation is
    # live. The import fails at its very end, after every module's top
    # level has run (REVIEW-1 F5), so an effect anywhere in core/ is seen.
    import atexit
    counts = {"on_change": 0}
    real_add = sublime._Settings.add_on_change

    def counting(self, *a):
        counts["on_change"] += 1
        return real_add(self, *a) if real_add else None
    sublime._Settings.add_on_change = counting
    if ROUTE == "l8-planted":               # the revert: an effect at a top
        plant("core/layout.py", "import bisect\n",
              "import bisect\nimport sublime as _s\n"
              "_s.load_settings('Preferences.sublime-settings')"
              ".add_on_change('x', lambda: 0)\n")
    with open(os.path.join(TREE, "core", "__init__.py"), "a") as f:
        f.write("\nraise ImportError('planted: the import fails at its "
                "end')\n")
    off()
    settle(lambda: False, 1)

    def effects():
        return (threading.active_count(), atexit._ncallbacks(),
                counts["on_change"], len(sublime._pending),
                len(sublime._delayed),
                sum(len(v) for v in sublime_plugin.all_callbacks.values()),
                len(zombie_commands()))
    before = effects()
    del STATUS[:]
    reload_boot()                           # the on: core does not import
    after = effects()
    check("the import failed: no core", live() is None
          and any("did not import" in m for m in STATUS), STATUS[-1:])
    check("it left no effect behind (threads, atexit, settings callbacks, "
          "timers, listeners, commands)", before == after, (before, after))
    check("its one command is boot's stand-in for the .tex row",
          boot_only_stand_in() == ["pdf_pane_forward_search"],
          boot_only_stand_in())
    # R-boot' (B3): the same failing import through a boot.py save whose
    # bytes changed, a generation live before it. What the failed import
    # added during that reload is counted: the live generation's own
    # effects end with its unload, and are not the import's.
    init = os.path.join(TREE, "core", "__init__.py")
    with open(init) as f:
        broken = f.read()
    with open(init, "w") as f:
        f.write(broken.split("\nraise ImportError('planted: the import fails")[0])
    edit_boot("good")
    reload_boot()
    settle(loaded)
    check("R-boot': a live generation first", live() is not None)
    with open(init, "w") as f:
        f.write(broken)
    edit_boot("an edit")
    threads0 = set(threading.enumerate())
    exits0, changes0 = atexit._ncallbacks(), counts["on_change"]
    timers0 = len(sublime._pending) + len(sublime._delayed)
    del STATUS[:]
    reload_boot()
    sublime.drain()
    # Only additions count: the live generation's unload unregisters its
    # own atexit hook (the scratch release, G-5), which is no import's.
    added = ([t.name for t in threading.enumerate() if t not in threads0],
             max(0, atexit._ncallbacks() - exits0),
             counts["on_change"] - changes0,
             max(0, len(sublime._pending) + len(sublime._delayed) - timers0),
             [type(el).__name__ for v in sublime_plugin.all_callbacks.values()
              for el in v if type(el).__module__.startswith(PKG + ".core")],
             len(zombie_commands()))
    check("R-boot': the import failed: no core", live() is None
          and any("did not import" in m for m in STATUS), STATUS[-1:])
    check("R-boot': it added no effect (threads, atexit, settings callbacks, "
          "timers, listeners, commands)", added == ([], 0, 0, 0, [], 0),
          added)

# =============================================== step 2: the mark and the detach

elif ROUTE in ("offon", "offon-nodetach"):
    if ROUTE == "offon-nodetach":            # the control: no detach (RR1)
        boot()._detach_all = lambda names: None
    # S-2: a mark of another process (a session's, restored) and a value
    # not of the mark's form are no marks: their tabs are detached like any.
    P3 = os.path.join(FILES, "m.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TAB3 = View(WIN, P3)
    TAB2.settings().set("pdf_pane_save_open", ["another process", "its gen"])
    TAB3.settings().set("pdf_pane_save_open", "not a mark")
    off()
    check("off: a tab with another process's mark, and one with no mark's "
          "form, detached like any; both values gone",
          detached(TAB2, P2) and detached(TAB3, P3)
          and mark_of(TAB2) is None and mark_of(TAB3) is None,
          [(t.file_name(), mark_of(t)) for t in (TAB2, TAB3)])
    check("off: no PdfPane listener", listeners() == [], listeners())
    check("off: no core module left in sys.modules", core_ids() == {},
          sorted(core_ids()))
    check("off: every tab detached (named nowhere, the off caption, Plain "
          "Text, the name recorded)", detached(TAB1, P1)
          and detached(TAB2, P2),
          [(t.file_name(), t.name(), t.syntax) for t in TABS])
    g_check("off")
    reload_boot()
    check("on: tab1 still open", TAB1.valid and TAB1 in WIN.views())
    check("on: every tab given back (its name, caption and syntax)",
          given_back(TAB1, P1) and given_back(TAB2, P2),
          [(t.file_name(), t.name(), t.syntax) for t in TABS])
    check("on: a fresh generation, rebuilt", new_generation()
          and settle(loaded))
    g_check("on")

elif ROUTE == "removal":
    off()
    shutil.rmtree(TREE)
    check("removed: every tab detached", detached(TAB1, P1)
          and detached(TAB2, P2))
    g_check("removed")

elif ROUTE == "transient":
    # A transient preview (a single click in the side bar) is a view of the
    # window only with include_transient (D-1').
    P3 = os.path.join(FILES, "t.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    peek = View(WIN, P3, transient=True)
    before = sha(P3)
    off()
    check("off: the transient tab is detached too", detached(peek, P3),
          (peek.file_name(), peek.name()))
    peek.dirty = True
    save(peek)
    check("and its save writes nothing", sha(P3) == before, sha(P3))
    reload_boot()
    check("on: given back", given_back(peek, P3))

elif ROUTE == "detach-raises":
    # D-1': every step of the detach on its own, and every view: a raise
    # in one never keeps a later tab attached, and the unload still stops
    # and forgets the generation.
    real = {name: getattr(View, name) for name in
            ("retarget", "set_name", "assign_syntax", "file_name")}
    for step in ("record", "retarget", "caption", "syntax", "name"):
        settings = TAB1.settings()
        real_set = settings.set

        def planted(*a, **k):
            raise RuntimeError("planted: the %s step raises" % step)
        if step == "record":
            settings.set = lambda key, value: planted() \
                if key == "pdf_pane_detached" else real_set(key, value)
        elif step == "retarget":
            TAB1.retarget = lambda p: planted() if p == "" \
                else real["retarget"](TAB1, p)
        elif step == "caption":
            TAB1.set_name = lambda n: planted() if n.endswith(OFF) \
                else real["set_name"](TAB1, n)
        elif step == "syntax":
            TAB1.assign_syntax = lambda x: planted() if x == PLAIN_TEXT \
                else real["assign_syntax"](TAB1, x)
        else:
            TAB1.file_name = planted
        off()
        for name in real:
            TAB1.__dict__.pop(name, None)
        settings.__dict__.pop("set", None)
        check("%s raises: the next tab is detached all the same" % step,
              detached(TAB2, P2), (TAB2.file_name(), TAB2.name()))
        # A name that cannot be read is taken as the PDF's (D-1, F-D):
        # only a retarget that raises leaves the tab named.
        check("%s raises: tab1 off its PDF unless its retarget raised"
              % step, (TAB1.file_name() is None) == (step != "retarget"),
              TAB1.file_name())
        if step == "name":
            # K8: a name that cannot be read counts as named, so no caption.
            check("name raises: tab1 still gets Plain Text, and no caption",
                  TAB1.name() != "v.pdf" + OFF
                  and TAB1.syntax == PLAIN_TEXT, (TAB1.name(), TAB1.syntax))
        check("%s raises: the unload still stopped and forgot the "
              "generation" % step, listeners() == [] and core_ids() == {},
              (listeners(), sorted(core_ids())))
        reload_boot()
        settle(loaded)

elif ROUTE == "give-back-missing":
    # J-7: a tab detached while off whose PDF is gone at the enable is given
    # back all the same: the rebuild returns early for it.
    off()
    os.rename(P1, P1 + ".away")
    reload_boot()
    check("given back although its PDF is missing (named, caption, mark "
          "gone)", given_back(TAB1, P1),
          (TAB1.file_name(), TAB1.name(),
           TAB1.settings().get("pdf_pane_detached")))
    settle(lambda: "not there" in TAB1.get_status("pdfpane_err"), 3)
    check("and the rebuild said why it has no pages",
          "not there right now" in TAB1.get_status("pdfpane_err"),
          TAB1.get_status("pdfpane_err"))
    os.rename(P1 + ".away", P1)

elif ROUTE == "detach-names":
    # D-2': the name given back is the tab's own, unless that names no
    # document -- a decoy of a save long over, REFUSAL -- and then its
    # PDF; a PDF renamed and restored without a save keeps its new name.
    decoy = os.path.join(tempfile.gettempdir(), "pdfpane-save-planted.txt")
    with open(decoy, "w") as f:
        f.write(TAB1.text)
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    TAB1.retarget(decoy)
    TAB2.retarget(REFUSAL)
    OLD3, NEW3 = (os.path.join(FILES, n) for n in ("old.pdf", "new.pdf"))
    shutil.copy(os.path.join(FIX, "outline.pdf"), NEW3)
    TAB3 = View(WIN, OLD3)
    TAB3.retarget(NEW3)
    off()
    recorded = [t.settings().get("pdf_pane_detached")
                for t in (TAB1, TAB2, TAB3)]
    check("off: the names recorded are the PDFs, and the renamed one's own",
          recorded == [P1, P2, NEW3], recorded)
    reload_boot()
    named = [t.file_name() for t in (TAB1, TAB2, TAB3)]
    check("on: given back to v.pdf and c.pdf, never the decoy or REFUSAL, "
          "and new.pdf to new.pdf", named == [P1, P2, NEW3], named)

elif ROUTE == "entry-save-broken-entry":
    undone = live().viewer.VIEWERS[TAB2.id()]
    undone.note_at(1, 60.0, 60.0, "to be undone")
    undone.undo_mark()
    plant("boot.py", "import importlib",
          "import importlib\nthis is not python")
    reload_boot()                       # the old boot's unload, then a raise
    check("boot.py broken: every tab detached (by the old boot's unload)",
          detached(TAB1, P1) and detached(TAB2, P2),
          [(t.file_name(), t.name()) for t in TABS])
    check("boot.py broken: no PdfPane listener", listeners() == [],
          listeners())
    g_check("boot.py broken")
    plant("boot.py", "import importlib\nthis is not python",
          "import importlib")
    reload_boot()                       # the same old dict's second unload
    check("fixed: given back and rebuilt", given_back(TAB1, P1)
          and given_back(TAB2, P2) and settle(loaded))
    crossed = live().viewer.VIEWERS.get(TAB2.id())
    check("L-6: the second unload handed nothing over the waiting hand-over: "
          "the undo crossed", crossed is not None
          and redo_count(crossed) == 1,
          crossed and (crossed.history.at, len(crossed.history.steps)))
    g_check("fixed")

elif ROUTE == "entry-save-broken-core":
    vouched = []
    real_vouched = boot()._vouched
    boot()._vouched = lambda: vouched.append(real_vouched()) or vouched[-1]
    plant("core/layout.py", *BROKEN)
    reload_boot()                       # boot.py saved, its bytes unchanged
    check("boot.py's bytes unchanged: the unload was vouched (no detach)",
          vouched == [True], vouched)
    check("core broken: every tab detached at the load", detached(TAB1, P1)
          and detached(TAB2, P2), [(t.file_name(), t.name()) for t in TABS])
    check("core broken: no PdfPane listener", listeners() == [], listeners())
    g_check("core broken")
    plant("core/layout.py", BROKEN[1], BROKEN[0])
    reload_boot()
    check("fixed: given back and rebuilt", given_back(TAB1, P1)
          and given_back(TAB2, P2) and settle(loaded))

elif ROUTE == "mark-lifetime":
    # S-1: the open-save mark is set on every view of the buffer at its
    # record's first pre and erased at its last post, after the holds'
    # release, each in its own try.
    fake_holds()
    V = live().viewer

    def marks():
        return [mark_of(v) for v in TAB1.buffer().views()]

    def held_save():
        """A refusal IX holds at the PDF (a read-only PDF on Windows: the
        flush fails, every view writes in place)."""
        for v in TAB1.buffer().views():
            v.settings().set("atomic_save", False)

        def failing(*a, **k):
            raise OSError("planted: the PDF is read-only")
        V.VIEWERS[TAB1.id()].flush_pending = failing
        live().savenet.why_unwritable = lambda *a, **k: "read-only"

    def plain_again():
        V.VIEWERS[TAB1.id()].__dict__.pop("flush_pending", None)
        V.VIEWERS[TAB1.id()].__dict__.pop("buffer_is_ours", None)
        for v in TAB1.buffer().views():
            v.settings().erase("atomic_save")

    def raising(what):
        def planted(view):
            raise RuntimeError("planted: the %s raises" % what)
        return planted

    real_set, real_erase = V.mark_save_open, V.erase_save_mark
    # The Save As last: the tab then shows the copy (the save net adopts it).
    for arm in ("ordinary", "twin", "refused", "raise in the set",
                "raise in the erase", "save as"):
        settle(loaded, 10)
        seen, held, clone = [], [], None
        before, marks_before = sha(P1), annotations(P1)
        if arm == "twin":
            clone = View(WIN, None, buf=TAB1.buf)
            clone._file = TAB1.file_name()
        add_mark(TAB1)
        if arm in ("refused", "raise in the set", "raise in the erase"):
            held_save()
        if arm == "save as":
            target = os.path.join(FILES, "copy.pdf")
            TAB1.retarget(target)        # Sublime renames before the pre
            # The fake view keeps no text the Viewer could read its page
            # lines back from; a Save As is refused unless they are.
            V.VIEWERS[TAB1.id()].buffer_is_ours = lambda: True
        if arm == "raise in the set":
            V.mark_save_open = raising("set")
        if arm == "raise in the erase":
            V.erase_save_mark = raising("erase")
        save(TAB1, inside=lambda: (seen.append(marks()),
                                   held.append(dict(HELD))))
        say("  %s: marks inside / after, holds inside / left" % arm,
            (seen, marks(), held, dict(HELD)))
        mine = [sublime_plugin.__dict__.get("_pdfpane_process"),
                live().host.GENERATION]
        if arm == "raise in the set":
            V.mark_save_open = real_set
            check("%s: no mark, and the save refused all the same "
                  "(v.pdf unchanged)" % arm,
                  seen == [[None]] and sha(P1) == before, sha(P1))
            check("%s: and its hold released" % arm,
                  bool(held[0]) and not HELD, (held, HELD))
        elif arm == "raise in the erase":
            V.erase_save_mark = real_erase
            check("%s: the hold released all the same" % arm,
                  bool(held[0]) and not HELD, (held, HELD))
            check("%s: and the save ended (named at its PDF)" % arm,
                  TAB1.file_name() == P1 and sha(P1) == before)
            for v in TAB1.buffer().views():
                v.settings().erase("pdf_pane_save_open")
        else:
            check("%s: the mark on every view of the buffer inside the save"
                  % arm, bool(seen) and all(m == mine for m in seen[0])
                  and len(seen[0]) == (2 if arm == "twin" else 1), seen)
            check("%s: and gone at its last post" % arm,
                  marks() == [None] * len(marks()), marks())
        if arm in ("ordinary", "twin"):
            check("%s: the mark written into v.pdf, the tab named at it"
                  % arm, annotations(P1) > marks_before
                  and TAB1.file_name() == P1, (annotations(P1), sha(P1)))
        if arm == "refused":
            check("%s: held at the PDF, released at the post; v.pdf "
                  "unchanged" % arm, bool(held[0]) and not HELD
                  and sha(P1) == before, (held, HELD, sha(P1)))
        if arm == "save as":
            check("%s: the copy at the target, a PDF the tab now shows" % arm,
                  pdf_head(target) and TAB1.file_name() == target,
                  (TAB1.file_name(), sha(target)))
        plain_again()
        if clone is not None:
            clone.close()
        TAB1.dirty = False

elif ROUTE == "stuck-writer":
    # F1-ii (B45, his decision 2026-10-30; was stuck-15b): a writer sharing
    # reading only holds the PDF, so PdfPane's own hold cannot be had, and
    # the refusal is the T-child -- at REFUSAL from its pre -- whatever that
    # handle shares. An unload inside the save (a vouched reload's, an
    # off's) retargets nothing (K-2; S-9's 15b park is gone); the write
    # fails at REFUSAL, and the PDF is never named while the writer can let
    # go of it.
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL

    def writer_holds(tab, pdf):
        fake_holds()
        DENIED.add(pdf)                 # another program's handle on it
        V = live().viewer
        V.VIEWERS[tab.id()].note_at(1, 50.0, 50.0, "a note")
        tab.dirty = True
        tab.settings().set("atomic_save", False)

        def failing(*a, **k):
            raise OSError("planted: another program holds it")
        V.VIEWERS[tab.id()].flush_pending = failing
        live().savenet.why_unwritable = lambda *a, **k: "held"

    def at_refusal(tab, since):
        # At REFUSAL, and no caption set on the named tab (K-CAP).
        return (tab.file_name() == REFUSAL
                and not captions_on_named(tab, since)
                and not tab.settings().get("pdf_pane_caption"))
    # R-boot: Sublime's reload lands inside c.pdf's save, before the write.
    writer_holds(TAB2, P2)
    before2 = sha(P2)
    state = []
    moved = {}
    since = len(SET_NAMES)
    save(TAB2, inside=lambda: (state.append(at_refusal(TAB2, since)),
                               moved.update(retargets_across(
        [TAB2], lambda: sublime_plugin.reload_plugin(PKG + ".boot"))),
        state.append(at_refusal(TAB2, since))))
    check("a writer holds c.pdf: the T-child, at REFUSAL from its pre, and "
          "still there after a vouched reload inside the save",
          state == [True, True], (TAB2.file_name(), state))
    check("and the reload retargeted nothing (K-2)", moved[TAB2.id()] == [],
          moved[TAB2.id()])
    check("and its write failed there: c.pdf unchanged", sha(P2) == before2)
    DENIED.discard(P2)                   # the other program closes
    settle(lambda: loaded_tab(TAB1))
    TAB2.dirty = True
    save(TAB2)
    check("then, a live generation: a save of it writes nothing at c.pdf",
          sha(P2) == before2 and TAB2.file_name() == REFUSAL,
          (sha(P2), TAB2.file_name()))
    # R-off: an off inside v.pdf's save.
    writer_holds(TAB1, P1)
    before1 = sha(P1)
    state = []
    moved = {}
    since = len(SET_NAMES)
    save(TAB1, inside=lambda: (state.append(at_refusal(TAB1, since)),
                               moved.update(retargets_across([TAB1], off)),
                               state.append(at_refusal(TAB1, since))))
    check("a writer holds v.pdf: the T-child, at REFUSAL from its pre, and "
          "still there after an off inside the save", state == [True, True],
          (TAB1.file_name(), state))
    check("and the off retargeted nothing (K-2)", moved[TAB1.id()] == [],
          moved[TAB1.id()])
    DENIED.discard(P1)                   # the other program closes
    TAB1.dirty = True
    save_all()
    check("then, PdfPane off and the PDF writable: a save writes nothing at "
          "v.pdf", sha(P1) == before1, sha(P1))

elif ROUTE == "stuck-unvouched":
    # S-3: an off inside v.pdf's save (diverted: named at its decoy) leaves
    # that tab named where the save put it, under the off caption only;
    # every other tab is detached.
    add_mark(TAB1)
    state = {}

    def inside():
        state["moved"] = retargets_across([TAB1], off)[TAB1.id()]
        state["name"] = TAB1.file_name()
        state["resting"] = (mark_of(TAB1) or [None] * 3)[2:3]
        state["caption"] = (TAB1.name(), TAB1.settings().get(
            "pdf_pane_caption"), TAB1.settings().get("pdf_pane_detached"))
        state["other"] = detached(TAB2, P2)
    save(TAB1, inside)
    check("off inside v.pdf's save: no retarget of its tab (K-2)",
          state["moved"] == [], state["moved"])
    check("and it is named at the decoy the save gave it, or nameless",
          decoy_or_none(state["name"]), state["name"])
    check("and no caption, no caption mark, no record (K-CAP)",
          state["caption"][0] != "v.pdf" + OFF
          and state["caption"][1:] == (None, None), state["caption"])
    check("every other tab detached", state["other"])
    before = sha(P1)
    TAB1.dirty = True
    save_all()
    check("a Save All while off writes nothing at v.pdf", sha(P1) == before,
          sha(P1))
    reload_boot()
    settle(lambda: loaded_tab(TAB2))
    check("at the on: stuck, its line, no caption, at its resting name (the "
          "decoy)", is_stuck(TAB1, P1) and state["resting"]
          and decoy_or_none(state["resting"][0]) and TAB1.file_name()
          == state["resting"][0], (TAB1.file_name(), TAB1.name()))

elif ROUTE == "stuck-nocore":
    # L-7''' (1): boot.py saved in the Save All before v.pdf, its bytes
    # unchanged (a vouched unload), core broken: the load with no core
    # detaches every tab but the one whose save is open.
    add_mark(TAB1)
    plant("core/layout.py", *BROKEN)
    state = {}

    def inside():
        state["moved"] = retargets_across([TAB1], lambda: (
            sublime_plugin.reload_plugin(PKG + ".boot")))[TAB1.id()]
        state["core"] = live()
        state["name"] = TAB1.file_name()
        state["resting"] = (mark_of(TAB1) or [None] * 3)[2:3]
        state["caption"] = (TAB1.name(), TAB1.settings().get(
            "pdf_pane_caption"), TAB1.settings().get("pdf_pane_detached"))
        state["other"] = detached(TAB2, P2)
    save(TAB1, inside)
    check("core broken inside v.pdf's save: no core", state["core"] is None)
    check("the no-core detach: no retarget of v.pdf's tab (K-2)",
          state["moved"] == [], state["moved"])
    check("and it is named at its decoy, or nameless",
          decoy_or_none(state["name"]), state["name"])
    check("no caption, no caption mark, no record (K-CAP)",
          state["caption"][0] != "v.pdf" + OFF
          and state["caption"][1:] == (None, None), state["caption"])
    check("and every other tab detached", state["other"])
    plant("core/layout.py", BROKEN[1], BROKEN[0])
    edit_boot("fixed")
    reload_boot()
    settle(lambda: loaded_tab(TAB2))
    check("at the next good load: stuck at its resting name (the decoy), "
          "its line, no caption", is_stuck(TAB1, P1)
          and state["resting"] and decoy_or_none(state["resting"][0])
          and TAB1.file_name() == state["resting"][0],
          (TAB1.file_name(), TAB1.name()))

elif ROUTE == "start-raises":
    START_PLANT = ("    V.judge_all()\n",
                   "    V.judge_all()\n"
                   "    raise RuntimeError('planted: the start raises')\n")
    plant("core/pdfpane.py", *START_PLANT)
    edit_boot("an edit")
    reload_boot()
    check("the start raised: every tab detached", detached(TAB1, P1)
          and detached(TAB2, P2), [(t.file_name(), t.name()) for t in TABS])
    check("and it says so", any("did not start" in m for m in STATUS),
          STATUS[-1:])
    g_check("the start raised")
    plant("core/pdfpane.py", *START_PLANT[::-1])
    edit_boot("fixed")
    reload_boot()
    check("fixed: given back and rebuilt", given_back(TAB1, P1)
          and given_back(TAB2, P2) and settle(loaded))

elif ROUTE == "core-broken-at-start":
    check("core broken at a start: no core", live() is None)
    check("every tab detached at the load", detached(TAB1, P1)
          and detached(TAB2, P2), [(t.file_name(), t.name()) for t in TABS])
    g_check("core broken at a start")
    plant("core/layout.py", BROKEN[1], BROKEN[0])
    edit_boot("fixed")
    reload_boot()
    check("fixed: given back and rebuilt", given_back(TAB1, P1)
          and given_back(TAB2, P2) and settle(loaded))

elif ROUTE == "forward-stand-in":
    # openinpdf change 12 (S8; rig RQ11, 4215 + 4213): with core's import
    # failed, Context.sublime-menu's caption-less entry named no command
    # and Sublime drew a greyed "Pdf Pane Forward Search" first in EVERY
    # text view's menu. boot.py exports a stand-in that hides everywhere,
    # only while core gave no command of that name: never beside core's.
    def forwards():
        return [c for c in command_classes()
                if command_name(c) == "pdf_pane_forward_search"]

    def hides(cls):
        """is_visible and is_enabled False in a .py, a .tex, by the menu's
        arguments (in_menu, an event) and by the key's (none)."""
        answers = []
        for name in ("t.py", "main.tex"):
            command = cls(View(None, os.path.join(FILES, name)))
            event = {"x": 1.0, "y": 1.0, "text_point": 0}
            answers += [command.is_visible(), command.is_enabled(),
                        command.is_visible(event=event, in_menu=True),
                        command.is_enabled(event=event, in_menu=True)]
        return not any(answers), answers

    check("stand-in: core broken at a start, no core", live() is None)
    found = forwards()
    hidden = hides(found[0]) if len(found) == 1 else (False, None)
    check("stand-in: exactly one pdf_pane_forward_search, boot's own",
          len(found) == 1 and found[0].__module__ == PKG + ".boot",
          [(c.__module__, c.__qualname__) for c in found])
    check("stand-in: it hides in every view (a .py, a .tex; the menu's "
          "arguments and the key's)", hidden[0], hidden[1])
    plant("core/layout.py", BROKEN[1], BROKEN[0])
    edit_boot("fixed")
    reload_boot()
    found = forwards()
    core = live()
    check("healed: exactly one pdf_pane_forward_search, core's; the "
          "stand-in gone",
          core is not None and len(found) == 1
          and found[0] is core.pdfpane.PdfPaneForwardSearchCommand,
          [(c.__module__, c.__qualname__) for c in found])
    off()
    check("off: no pdf_pane_forward_search registered", forwards() == [],
          [(c.__module__, c.__qualname__) for c in forwards()])

elif ROUTE == "saving-rebuild":
    # D-4'' and D-4''' within one generation: a keyed tab with no Viewer
    # (restored, its renderer not found yet) whose save is open when the
    # renderer arrives (with_backend's callback, rebuild_views) is neither
    # retargeted nor attached inside the save's gap; rebuild_views records
    # it on the save's record, and the record's last post, after the finish,
    # attaches exactly those (D-4''').
    V = live().viewer
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    add_mark(TAB1)
    ITEMS = V.VIEWERS[TAB1.id()].pending_items()

    def restored(name, marks=True, dirty=True):
        """A restored keyed tab with no Viewer, at files/<name>."""
        path = os.path.join(FILES, name)
        shutil.copy(os.path.join(FIX, "outline.pdf"), path)
        tab = View(WIN, path)
        if marks:
            tab.settings().set("pdf_pane_pending", list(ITEMS))
        tab.dirty = dirty
        return tab, path

    def recorded(tab):
        gap = V.SAVES.get(tab.buffer_id())
        return list(gap.skipped) if gap is not None else None

    def laid_out(tab):
        viewer = V.VIEWERS.get(tab.id())
        return viewer is not None and viewer.layout is not None

    # (a) refused (a T-child: marks, no Viewer): skipped, recorded, then
    # attached after the post, with pages.
    TAB3, P3 = restored("a.pdf")
    before = sha(P3)
    state = {}

    def inside_a():
        state["refused at"] = TAB3.file_name()
        V.rebuild_views()
        sublime.drain()
        state["after the rebuild"] = TAB3.file_name()
        state["attached"] = TAB3.id() in V.VIEWERS
        state["recorded"] = recorded(TAB3)
    save(TAB3, inside_a)
    check("(a) the save of the tab with no Viewer is refused at REFUSAL",
          state["refused at"] == REFUSAL, state["refused at"])
    check("(a) the rebuild inside its gap neither retargets it nor "
          "attaches it, and records it", state["after the rebuild"] == REFUSAL
          and not state["attached"] and state["recorded"] == [TAB3.id()],
          state)
    check("(a) after the post: attached, named at its PDF",
          TAB3.id() in V.VIEWERS and TAB3.file_name() == P3,
          (TAB3.file_name(), TAB3.id() in V.VIEWERS))
    settled("(a) its pages", lambda: laid_out(TAB3))
    check("(a) a.pdf unchanged", sha(P3) == before, sha(P3))

    # (a) diverted (a completed save, no marks): attached after the post,
    # and its clean tab's read-back ASKED (_attach_skipped) -- and, under F1
    # (the buffer's reload_file_on_change False), dormant: nothing issued.
    TAB4, P4 = restored("b.pdf", marks=False)
    # Whether it was ISSUED, not whether it is still running: a load delivered
    # in save()'s last drain can already have ended it (review R3-3).
    issued, real_read_back = [], V.read_back
    V.read_back = lambda view: issued.append(real_read_back(view)) or issued[-1]
    save(TAB4, lambda: (V.rebuild_views(), sublime.drain()),
         clean_at_post=True)
    V.read_back = real_read_back
    check("(a) diverted: attached after the post, its read-back asked and "
          "dormant under F1 (the gate in read_back: nothing issued)",
          TAB4.id() in V.VIEWERS and issued and True not in issued,
          (TAB4.id() in V.VIEWERS, issued))
    settled("(a) diverted: its pages", lambda: laid_out(TAB4))
    sublime_plugin.on_revert(TAB4.id())          # Sublime's read lands
    sublime.drain()
    check("(a) diverted: with pages, its read-back ended",
          laid_out(TAB4) and TAB4.buffer_id() not in V._reading,
          (laid_out(TAB4), TAB4.buffer_id() in V._reading))

    # (b) a view still loading at the rebuild is not recorded; its on_load
    # judges it (M3): restored clean with a list, the list is stale.
    TAB5, P5 = restored("c5.pdf", dirty=False)
    TAB5.loading = True
    state = {}

    def inside_b():
        V.rebuild_views()
        sublime.drain()
        state["recorded"] = recorded(TAB5)
    save(TAB5, inside_b)
    sublime.drain()
    check("(b) a loading view is not recorded, and not attached at the post",
          state["recorded"] == [] and TAB5.id() not in V.VIEWERS, state)
    TAB5.loading = False
    sublime_plugin.on_load(TAB5.id())
    sublime.drain()
    check("(b) its on_load judges it: the stale list dropped (M3)",
          TAB5.settings().get("pdf_pane_pending") is None,
          TAB5.settings().get("pdf_pane_pending"))

    # (c) after a discovery error, the skipped tab gets what its siblings
    # get: "no renderer yet", and a try counted.
    backend = V._backend
    V._backend, V._backend_error = None, "planted: no renderer found"
    TAB6, P6 = restored("c6.pdf")
    SIB, PS = restored("c7.pdf", marks=False, dirty=False)
    save(TAB6, lambda: (V.rebuild_views(), sublime.drain()))
    said = TAB6.get_status("pdfpane_err")
    check("(c) the skipped tab gets its siblings' 'no renderer yet' and a "
          "try", "no renderer yet" in said and TAB6.id() in V._tried
          and "no renderer yet" in SIB.get_status("pdfpane_err"),
          (said, TAB6.id() in V._tried))
    V._backend, V._backend_error = backend, None

    # (d) a view in _tried, skipped, is attached at the post (at step 3 a
    # carried view is in _tried: C-2', C-9; planted here).
    TAB8, P8 = restored("d.pdf")
    V._tried.add(TAB8.id())
    save(TAB8, lambda: (V.rebuild_views(), sublime.drain()))
    check("(d) a skipped view already in _tried is attached at the post",
          TAB8.id() in V.VIEWERS)
    settled("(d) its pages", lambda: laid_out(TAB8))

    # (e) went with the belt ((C) C-8, 2026-10-31): it planted a write
    # reaching the PDF past the divert and checked that the attach came
    # after the belt put it back. A plain save no longer snapshots, so that
    # order has no subject; the write itself is X-API (savenet_probe 218).

    # (f) an adopted view (C-60: a clone left by a tab closed without a
    # hook) skipped as well is attached once, by _attach_adopted -- also
    # when that attach builds no Viewer (no renderer at the post), so
    # nothing but its id tells the post's step to leave it alone.
    TABA = View(WIN, os.path.join(FILES, "f.pdf"))
    shutil.copy(os.path.join(FIX, "outline.pdf"), TABA.file_name())
    V.attach(TABA)
    settled("(f) f.pdf's pages", lambda: laid_out(TABA))
    clone = View(WIN, None, buf=TABA.buf)
    clone._file = TABA.file_name()
    TABA.valid = False                           # closed without a hook
    WIN._views.remove(TABA)
    clone.dirty = True
    calls = []
    real_attach = V.attach

    def counting(view, *a, **k):
        if view is clone:
            calls.append(1)
        return real_attach(view, *a, **k)
    V.attach = counting
    state = {}

    def inside_f():
        V.rebuild_views()
        sublime.drain()
        state["recorded"] = recorded(clone)
        # No renderer at the post: its location answered with none (the
        # tool map's W4: a heir of an unanswered location waits instead).
        V._backend, V._backend_error = None, "none here"
    save(clone, inside_f)
    V._backend, V._backend_error = backend, None
    V.attach = real_attach
    say("  (f) recorded / attach calls", (state.get("recorded"), len(calls)))
    check("(f) the adopted clone, recorded too, is attached once, by "
          "_attach_adopted", state.get("recorded") == [clone.id()]
          and len(calls) == 1, (state, len(calls)))

    # (g) a stopped generation attaches nothing at its posts.
    TABB, PB = restored("g.pdf")

    def inside_g():
        V.rebuild_views()
        sublime.drain()
        live().host.retired = True
    save(TABB, inside_g)
    attached = TABB.id() in V.VIEWERS
    live().host.retired = False
    check("(g) with host.retired, nothing attached at the post", not attached)


# ===================================================== review 1: F1 and after

elif ROUTE in ("rv-waiter-in-gap", "rv-waiter-in-gap-windows"):
    # The review's F3 (its route rv-waiter-in-gap, kept as it wrote it): a
    # restart's keyed tab, its renderer not found yet, plugin_loaded's own
    # rebuild call, then a save of that tab opens, and the renderer arrives
    # INSIDE the save's gap. D-4'' must hold: no Viewer made inside the gap,
    # the tab recorded and attached after the post (D-4'''). Off Windows
    # the start is master's (with_backend(rebuild_views)); the "-windows"
    # arm runs the start's per-tab wait (sys.platform win32 for the call
    # only: the tab's location is this system's either way), whose deferred
    # attach re-checks the open save (V._rebuild_waited).
    V = live().viewer
    P_ = live().pdfpane
    REFUSAL = P_.PdfPaneListener.REFUSAL
    add_mark(TAB1)
    ITEMS = V.VIEWERS[TAB1.id()].pending_items()
    path = os.path.join(FILES, "w.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), path)
    TABW = View(WIN, path)
    TABW.settings().set("pdf_pane_pending", list(ITEMS))
    TABW.dirty = True
    before = sha(path)
    backend = V._backend
    # Not answered, and no run of its own (a run is in flight).
    V._backend, V._backend_error = None, None
    V._discovery_started = True
    real_platform = sys.platform
    if ROUTE.endswith("-windows"):
        sys.platform = "win32"
    try:
        if hasattr(P_, "rebuild_at_start"):
            P_.rebuild_at_start()               # plugin_loaded's own call
        else:
            V.with_backend(V.rebuild_views)     # master's plugin_loaded
    finally:
        sys.platform = real_platform
    sublime.drain()
    state = {"before the save": TABW.id() in V.VIEWERS}
    if not ROUTE.endswith("-windows"):
        # Off Windows the start is master's: one wait, for this system's
        # answer, then rebuild_views over every tab (the review's F3).
        waits = ([callback for callback, _late in V._NATIVE.waiters]
                 if hasattr(V, "_NATIVE") else None)   # master: no _NATIVE
        check("rv: off Windows the start waits as master's: rebuild_views "
              "itself on this system's answer, no per-tab wait",
              waits is None or waits == [V.rebuild_views], waits)

    def inside():
        state["refused at"] = TABW.file_name()
        V._publish(backend, None)               # the renderer arrives
        sublime.drain()
        state["attached in the gap"] = TABW.id() in V.VIEWERS
        gap = V.SAVES.get(TABW.buffer_id())
        state["recorded"] = list(gap.skipped) if gap is not None else None
        state["name in the gap"] = TABW.file_name()
    save(TABW, inside)
    sublime.drain()
    say("  state", state)
    check("rv: no Viewer before the save (waiting for the renderer)",
          not state["before the save"], state)
    check("rv: the save was refused at REFUSAL (a keyed tab, no Viewer)",
          state["refused at"] == REFUSAL, state)
    check("rv: D-4'': no Viewer made inside the save's gap; recorded",
          not state["attached in the gap"]
          and state["recorded"] == [TABW.id()], state)
    check("rv: D-4''': attached after the post, named at its PDF",
          TABW.id() in V.VIEWERS and TABW.file_name() == path,
          (TABW.file_name(), TABW.id() in V.VIEWERS))
    settled("rv: its pages", lambda: V.VIEWERS.get(TABW.id()) is not None
            and V.VIEWERS[TABW.id()].layout is not None)
    check("rv: w.pdf unchanged", sha(path) == before)
    check("rv: its marks kept (mirror or Viewer)",
          len(V.VIEWERS[TABW.id()].pending_items()) == len(ITEMS),
          len(V.VIEWERS[TABW.id()].pending_items()))

elif ROUTE == "x-unload-raises":
    # Each step of the unload on its own (REVIEW-1 F1): the enumeration of
    # the tabs raises once, at the names; the generation is still stopped
    # and forgotten, and the tabs still detached.
    # The detach's enumeration itself raising, outside every buffer's own
    # try: HOOKED is still stopped and the generation forgotten, so no two
    # generations meet one tab.
    old = live()

    def raising():
        raise RuntimeError("planted: the tab enumeration raises")
    boot()._groups = raising
    off()
    check("the unload still stopped the old generation (no Viewer left)",
          not old.viewer.VIEWERS, len(old.viewer.VIEWERS))
    check("and forgot it", core_ids() == {}, sorted(core_ids())[:3])
    # The vouch itself raising counts as no vouch: a boot.py save with its
    # bytes unchanged then detaches, and the load gives back.
    boot_on = []
    reload_boot()
    settle(loaded)
    check("then on: one generation on the tabs (one guard, the new Viewers)",
          listeners() == [PKG + ".core.pdfpane"] and all(
              live().viewer.VIEWERS.get(t.id()) is not None for t in TABS)
          and not old.viewer.VIEWERS, listeners())
    boot()._vouched = lambda: (_ for _ in ()).throw(
        RuntimeError("planted: the vouch raises"))
    real_detach = boot()._detach_all

    def watched():
        boot_on.append(1)
        return real_detach()
    boot()._detach_all = watched
    reload_boot()
    check("a vouch that raises is no vouch: the tabs detached on the way, "
          "given back after", boot_on and given_back(TAB1, P1)
          and given_back(TAB2, P2), (boot_on, TAB1.file_name(), TAB1.name()))
    # The give back raising leaves the load going on.
    off()
    boot_now = []
    real_take = sublime_plugin.load_module

    def planting(m):
        if m.__name__ == PKG + ".boot":
            boot_now.append(m)
            m._give_back_all = lambda: (_ for _ in ()).throw(
                RuntimeError("planted: the give back raises"))
        return real_take(m)
    sublime_plugin.load_module = planting
    reload_boot()
    sublime_plugin.load_module = real_take
    check("a give back that raises: the generation starts all the same "
          "(its tabs rebuilt)", bool(boot_now) and settle(loaded, 10),
          [t.id() in live().viewer.VIEWERS for t in TABS])


elif ROUTE == "l4-alone":
    # L-4 alone (REVIEW-1 F4): the unload's forget also pops the names boot
    # exported, so a class gone from core/ shows L-4 only where the unload
    # never reaches the forget. Here it raises; the re-run of boot.py still
    # drops the names its last run exported.
    PROBE_CLASS = ("import traceback\n",
                   "import traceback\n\nimport sublime_plugin\n\n\n"
                   "class PdfPaneFinduiProbeCommand(sublime_plugin."
                   "TextCommand):\n    def run(self, edit):\n        pass\n")
    plant("core/findui.py", *PROBE_CLASS)
    edit_boot("an edit")
    reload_boot()
    check("a command defined in findui.py is registered",
          "PdfPaneFinduiProbeCommand" in [c.__name__ for c in
                                          command_classes()])
    plant("core/findui.py", *PROBE_CLASS[::-1])
    edit_boot("the class removed")

    def no_forget(package):
        raise RuntimeError("planted: the forget raises")
    boot()._forget_generation = no_forget
    reload_boot()
    names = [c.__name__ for c in command_classes()]
    check("the forget never ran, and the removed class is neither "
          "registered nor in boot's dict", "PdfPaneFinduiProbeCommand"
          not in names and "PdfPaneFinduiProbeCommand" not in vars(boot()),
          [n for n in names if "Findui" in n])


# ========================== review 1: the detach and the give back per buffer

elif ROUTE in ("x-clone-off", "x-twin-off", "x-unkeyed-clone-off"):
    # D-1''': v.pdf split. A Split View clone copies the settings (keyed),
    # a twin is keyed with a Viewer of its own, a restored clone carries no
    # pdf_pane_path (R28). At an off every view of the buffer gets the off
    # caption, Plain Text and the mark, with one retarget(""); at the on
    # every view is given back.
    if ROUTE == "x-unkeyed-clone-off":
        clone = View(WIN, None, buf=TAB1.buf)
        clone._file = TAB1.file_name()
    else:
        clone = View(WIN, P1, buf=TAB1.buf)
    clone.syntax = TAB1.syntax
    if ROUTE == "x-twin-off":
        live().viewer.attach(clone)
        settle(lambda: live().viewer.VIEWERS.get(clone.id()) is not None, 5)
    before = TAB1.retargets.count("")
    off()
    check("off: both views of the buffer detached (the off caption, Plain "
          "Text, the mark)", detached(TAB1, P1) and detached(clone, P1),
          [(v.file_name(), v.name(), v.syntax) for v in (TAB1, clone)])
    check("off: one retarget(\"\") for the buffer",
          TAB1.retargets.count("") - before == 1,
          TAB1.retargets.count("") - before)
    reload_boot()
    settle(loaded)
    check("on: both views given back (named, their own caption, the page "
          "syntax)", given_back(TAB1, P1) and given_back(clone, P1),
          [(v.file_name(), v.name(), v.syntax) for v in (TAB1, clone)])

elif ROUTE == "x-group-raises":
    # D-1''': each step of a buffer on each view on its own, and each
    # buffer on its own: a raise at the first view's caption.
    clone = View(WIN, None, buf=TAB1.buf)
    clone._file = TAB1.file_name()

    def planted(n):
        if n.endswith(OFF):
            raise RuntimeError("planted: the caption raises")
        View.set_name(TAB1, n)
    TAB1.set_name = planted
    off()
    del TAB1.set_name
    check("the second view still Plain Text and marked, its caption set",
          clone.syntax == PLAIN_TEXT and detached(clone, P1),
          (clone.name(), clone.syntax))
    check("the first view still Plain Text and marked", TAB1.syntax ==
          PLAIN_TEXT and TAB1.settings().get("pdf_pane_detached") == P1)
    check("the next buffer detached", detached(TAB2, P2))
    reload_boot()
    settle(loaded)
    # A raise that escapes the first buffer's detach altogether (review 2
    # R2-3): the next buffer is still detached.
    real_keyed, calls = boot()._keyed, []

    def keyed_once(views):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("planted: the first buffer's detach raises")
        return real_keyed(views)
    boot()._keyed = keyed_once
    off()
    check("a raise escaping the first buffer: the next buffer detached",
          detached(TAB2, P2), (TAB2.file_name(), TAB2.name()))

elif ROUTE == "x-leaf-names":
    # D-2' by leaf, case-folded: a decoy and REFUSAL spelled in another
    # case, the decoy through another spelling of the temp folder (as an
    # 8.3 one would be), are recognised: their tabs are given back to the
    # PDF.
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    other = os.path.join(FILES, "TEMP~1")
    os.symlink(tempfile.gettempdir(), other)
    decoy = os.path.join(other, "PdfPane-Save-planted.TXT")
    with open(decoy, "w") as f:
        f.write(TAB1.text)
    refusal = os.path.join(os.path.dirname(os.path.dirname(REFUSAL)),
                           "PDFPANE-NOT-SAVED", "Not-Saved")
    TAB1.retarget(decoy)
    TAB2.retarget(refusal)
    off()
    recorded = [t.settings().get("pdf_pane_detached") for t in TABS]
    check("off: both recorded to be given back to their PDFs",
          recorded == [P1, P2], recorded)
    reload_boot()
    check("on: named at v.pdf and c.pdf",
          [t.file_name() for t in TABS] == [P1, P2],
          [t.file_name() for t in TABS])

elif ROUTE in ("x-orphan-off", "x-orphan-giveback"):
    # M-1: a buffer is PdfPane's as the save guard says at a pre. Close
    # Selected Tabs closes v.pdf's original with no close hook and leaves
    # an unkeyed clone named at v.pdf, an orphan Viewer holding the
    # document (15g); an off before I2 adopts it detaches it.
    survivor = View(WIN, None, buf=TAB1.buf)
    survivor._file = TAB1.file_name()
    survivor.ro = True                  # a PdfPane buffer is read-only
    TAB1.close()                        # no on_pre_close: hookless
    before = sha(P1)
    off()
    check("off: the survivor detached", detached(survivor, P1),
          (survivor.file_name(), survivor.name(), survivor.syntax))
    survivor.dirty = True
    save_all()
    check("off: Save All leaves v.pdf as it was", sha(P1) == before, sha(P1))
    if ROUTE == "x-orphan-giveback":
        reload_boot()
        check("on: given back by its mark (named v.pdf, its own caption)",
              given_back(survivor, P1),
              (survivor.file_name(), survivor.name(), survivor.syntax))
        sublime_plugin.on_activated(survivor.id())
        settle(lambda: survivor.id() in live().viewer.VIEWERS, 10)
        check("then adopted at its activation (I2): keyed, with a Viewer",
              survivor.settings().get("pdf_pane_path") == P1
              and survivor.id() in live().viewer.VIEWERS,
              survivor.settings().get("pdf_pane_path"))

elif ROUTE == "x-erase-raise":
    # The mark's erase in an outer finally (M-1): a raise in the post's
    # cleanup (_unlink_decoy) leaves no mark, and a later off detaches the
    # tab; the live core reads an open save from its ledger anyway.
    L = live().pdfpane.PdfPaneListener

    def failing(gap):
        raise RuntimeError("planted: the unlink raises")
    L._unlink_decoy = staticmethod(failing)
    add_mark(TAB1)
    save(TAB1)
    del L._unlink_decoy
    check("after the post: no mark left", mark_of(TAB1) is None,
          mark_of(TAB1))
    off()
    check("then an off: the tab detached", detached(TAB1, P1),
          (TAB1.file_name(), TAB1.name()))
    g_check("then, off")

elif ROUTE == "x-mark-unset":
    # M-1: the mark's set raising at _open; an off inside that save still
    # sees the save open (the ledger) and leaves the tab named.
    V = live().viewer

    def failing(view):
        raise RuntimeError("planted: the mark's set raises")
    V.mark_save_open = failing
    add_mark(TAB1)
    state = {}

    def inside():
        state["mark"] = mark_of(TAB1)
        state["moved"] = retargets_across([TAB1], off)[TAB1.id()]
        state["name"] = TAB1.file_name()
    save(TAB1, inside)
    check("no mark was set", state["mark"] is None, state["mark"])
    check("an off inside the save: no retarget of its tab (K-2)",
          state["moved"] == [], state["moved"])
    check("and it is where the save put it, or nameless",
          decoy_or_none(state["name"]), state["name"])
    before = sha(P1)
    TAB1.dirty = True
    save_all()
    check("a Save All while off writes nothing at v.pdf", sha(P1) == before,
          sha(P1))

elif ROUTE == "x-step1-raises":
    # D-1''' step 1: the give-back name raising falls back to the PDF.
    def failing(name, pdf):
        raise RuntimeError("planted: the give-back name raises")
    live().pdfpane.give_back_name = failing
    off()
    check("the buffer detached, to be given back to its PDF",
          detached(TAB1, P1) and detached(TAB2, P2),
          [t.settings().get("pdf_pane_detached") for t in TABS])

elif ROUTE == "x-retarget-fails":
    # D-1''': the name checked after the one retarget(""), retried once
    # through another view; still named, no off caption, and a line.
    clone = View(WIN, None, buf=TAB1.buf)
    clone._file = TAB1.file_name()

    def keeping(view):
        def retarget(p):
            if p != "":
                View.retarget(view, p)
        return retarget
    TAB1.retarget = keeping(TAB1)
    off()
    check("TAB1's retarget left the name: retried through the clone, "
          "detached", detached(TAB1, P1) and detached(clone, P1),
          (TAB1.file_name(), TAB1.name()))
    del TAB1.retarget
    reload_boot()
    settle(loaded)
    clone.retarget = keeping(clone)
    TAB1.retarget = keeping(TAB1)
    printed = []
    import builtins
    real_print = builtins.print
    builtins.print = lambda *a, **k: (printed.append(" ".join(map(str, a))),
                                      real_print(*a, **k))
    off()
    builtins.print = real_print
    check("both retargets leave the name: no off caption on a tab still "
          "named v.pdf", TAB1.file_name() == P1
          and not TAB1.name().endswith(OFF), (TAB1.file_name(), TAB1.name()))
    check("and a line says so", any("could not take" in p for p in printed))

elif ROUTE == "x-giveback-unnamed":
    # D-3'': the give back's retarget failing keeps the marks, says so,
    # and the next load gives the tab back.
    off()
    TAB1.retarget = lambda p: None if p else View.retarget(TAB1, p)
    printed = []
    import builtins
    real_print = builtins.print
    builtins.print = lambda *a, **k: (printed.append(" ".join(map(str, a))),
                                      real_print(*a, **k))
    reload_boot()
    builtins.print = real_print
    check("the give back's retarget failed: still unnamed, its mark kept",
          TAB1.file_name() is None
          and TAB1.settings().get("pdf_pane_detached") == P1,
          (TAB1.file_name(), TAB1.settings().get("pdf_pane_detached")))
    check("and a line says so", any("could not give" in p for p in printed))
    del TAB1.retarget
    reload_boot()                       # the next load (boot.py saved)
    check("the next load gives it back", given_back(TAB1, P1),
          (TAB1.file_name(), TAB1.name(), TAB1.syntax))

elif ROUTE == "x-nameless-caption":
    # D-1''' step 3: a keyed buffer with no name (nothing a save could
    # hit) gets the off caption and Plain Text, and no mark.
    P3 = os.path.join(FILES, "n.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TABN = View(WIN, P3)
    TABN._file = None
    off()
    check("a nameless keyed tab: the off caption, Plain Text, no mark",
          TABN.name() == "n.pdf" + OFF and TABN.syntax == PLAIN_TEXT
          and TABN.settings().get("pdf_pane_detached") is None,
          (TABN.name(), TABN.syntax,
           TABN.settings().get("pdf_pane_detached")))
    # K7: at the on, D-3''s trailing give_back_caption gives the nameless
    # tab its caption back through caption_if_nameless -- here with its PDF
    # gone, so prepare_view, which would also do it, never comes.
    os.remove(P3)
    reload_boot()
    check("K7: the nameless tab's caption given back at the on, its mark "
          "erased, still nameless", TABN.name() == "n.pdf"
          and not TABN.settings().get("pdf_pane_caption")
          and TABN.file_name() is None,
          (TABN.name(), TABN.settings().get("pdf_pane_caption")))


elif ROUTE == "x-facts-raise":
    # M-1's fallback: the live core's buffer_facts raising falls back to
    # boot's own copy of the guard's tests, so a keyed buffer and one the
    # guard recognises by its content are detached all the same.
    P3 = os.path.join(FILES, "k.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    content = View(WIN, None)
    content._file = P3
    content.ro = True                    # read-only page lines named a PDF

    def failing(views):
        raise RuntimeError("planted: buffer_facts raises")
    live().pdfpane.buffer_facts = failing
    off()
    check("the keyed buffer detached", detached(TAB1, P1) and detached(TAB2, P2),
          [(t.file_name(), t.name()) for t in TABS])
    check("the content-recognised buffer detached", detached(content, P3),
          (content.file_name(), content.name(), content.syntax))


# ======================================================= review 2 (round 2)

elif ROUTE == "y-nocore-foreign":
    # A start with core broken; v.pdf restored carrying a mark of ANOTHER
    # process (the last session's): no mark (S-2), so it is detached.
    check("no core", live() is None)
    check("the tab with another process's mark detached", detached(TAB1, P1),
          (TAB1.file_name(), TAB1.name()))
    g_check("no core, foreign mark")

elif ROUTE == "y-nameless-on":
    # A nameless keyed tab at an off/on: the off caption goes at the on.
    P3 = os.path.join(FILES, "n.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TABN = View(WIN, P3)
    TABN._file = None
    off()
    say("  off", (TABN.name(), TABN.syntax))
    reload_boot()
    settle(loaded)
    settle(lambda: TABN.id() in live().viewer.VIEWERS, 5)
    say("  on", (TABN.file_name(), TABN.name(), TABN.syntax,
                 TABN.id() in live().viewer.VIEWERS))
    check("on: the nameless tab no longer says PdfPane is off",
          not TABN.name().endswith(OFF), TABN.name())

elif ROUTE == "y-others-untouched":
    # Views that are not PdfPane's are never touched by an off/on.
    txt = os.path.join(FILES, "notes.txt")
    with open(txt, "w") as f:
        f.write("hello\n")
    plain = View(WIN, None)
    plain._file = txt
    plain.set_name("")
    plain.syntax = "Packages/Python/Python.sublime-syntax"
    ro = View(WIN, None)
    ro._file = os.path.join(FILES, "other.pdf")   # a read-only view of a .pdf
    ro.ro = True
    ro.text = "line one\nline two\n"
    ro.syntax = "Packages/Text/Plain text.tmLanguage"
    real_find = View.find

    def find(self, pattern, start):
        if self is ro:
            i = self.text.find("l", start) if start < len(self.text) else -1
            return sublime.Region(i, i + 1) if i >= 0 else None
        return real_find(self, pattern, start)
    View.find = find
    View.line = lambda self, p: sublime.Region(p, self.text.find("\n", p)
                                               if self is ro else p)
    before = [(v.file_name(), v.name(), v.syntax) for v in (plain, ro)]
    off()
    mid = [(v.file_name(), v.name(), v.syntax) for v in (plain, ro)]
    reload_boot()
    settle(loaded)
    after = [(v.file_name(), v.name(), v.syntax) for v in (plain, ro)]
    check("off: other views untouched", mid == before, mid)
    check("on: other views untouched", after == before, after)

elif ROUTE == "y-clone-made-off":
    # A clone made while PdfPane is off (no record on it): given back with
    # the buffer.
    off()
    clone = View(WIN, None, buf=TAB1.buf)
    clone._file = TAB1.file_name()
    clone.syntax = PLAIN_TEXT
    clone.set_name("")
    reload_boot()
    settle(loaded)
    say("  on: clone", (clone.file_name(), clone.name(), clone.syntax))
    check("on: the clone named at v.pdf, on the page syntax",
          clone.file_name() == P1 and (clone.syntax or "").endswith(
              "PdfPane Pages.sublime-syntax"), (clone.syntax,))


elif ROUTE == "y-redetach-giveback-fails":
    # A tab detached twice -- a start that raised, then the next unload --
    # whose give back then fails: never the PDF's name as the caption of a
    # tab named nowhere (a Save As would be prefilled with it). Its first
    # detach's record is the caption's too: no caption mark is added.
    START_PLANT = ("    V.judge_all()\n",
                   "    V.judge_all()\n"
                   "    raise RuntimeError('planted: the start raises')\n")
    plant("core/pdfpane.py", *START_PLANT)
    edit_boot("an edit")
    reload_boot()                           # detached, and again at the raise
    plant("core/pdfpane.py", *START_PLANT[::-1])
    edit_boot("fixed")
    real_retarget = TAB1.retarget

    def refusing(path):
        if path:
            raise RuntimeError("planted: the give back's retarget fails")
        real_retarget(path)
    TAB1.retarget = refusing
    reload_boot()                           # detached a third time; give back
    settle(loaded, 5)
    say("  v.pdf's tab", (TAB1.file_name(), TAB1.name()))
    check("the give back failed: v.pdf's tab is named nowhere",
          TAB1.file_name() is None)
    check("and its caption is not the PDF's name", TAB1.name() != "v.pdf",
          TAB1.name())
    check("no caption mark on it", TAB1.settings().get("pdf_pane_caption")
          is None)
    check("c.pdf given back", given_back(TAB2, P2),
          (TAB2.file_name(), TAB2.name()))
# ============================================= step 3: the retired generation

elif ROUTE == "retired-cancel":
    # A locked e.pdf's prompt up; an off/on, whose new prompt replaces it.
    # Sublime calls the old prompt's on_cancel then, and it belongs to a
    # stopped generation: it does nothing (G-7). (Before pwfocus C2 a
    # cancel closed e.pdf, a clean tab with no marks -- PM-2's mechanics; no
    # cancel closes now, his QF1.)
    E = encrypted("e.pdf")
    TABE = View(WIN, E)
    WIN.front = TABE            # pwfocus: only the tab in front is asked
    live().viewer.rebuild_views()
    check("e.pdf locked: its prompt is up", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10), WIN.panel and WIN.panel["caption"])
    old_panel = WIN.panel
    off()
    reload_boot()
    settle(loaded)
    # pwfocus (X-PF-GEN): the old generation's prompt stays up, inert, and
    # holds the gate -- the new generation shows nothing over it.
    settle(lambda: WIN.panel is not old_panel, 3)
    check("on: the old prompt stays up, nothing shown over it (X-PF-GEN)",
          WIN.panel is old_panel, WIN.panel and WIN.panel["caption"])
    # G-7's witness (review F4): no cancel closes anything since QF1, so the
    # old prompt's cancel is made observable -- e.pdf gone at that moment, a
    # live cancel would read the path and write "not there right now".
    with open(E, "rb") as fh:
        kept_bytes = fh.read()
    os.unlink(E)
    TABE.set_status("pdfpane_err", "")
    WIN.escape()
    check("the old prompt's Cancel did nothing (G-7): no line written, "
          "e.pdf's tab open", TABE.valid
          and "not there right now" not in TABE.get_status("pdfpane_err"),
          TABE.get_status("pdfpane_err"))
    with open(E, "wb") as fh:
        fh.write(kept_bytes)
    live().pdfpane.PdfPaneReloadCommand(TABE).run(None)
    check("Reload: the new generation asks for e.pdf", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10), WIN.panel and WIN.panel["caption"])
    WIN.enter(PASSWORD)
    check("the new prompt's answer opens e.pdf in the new generation",
          settle(lambda: getattr(live().viewer.VIEWERS.get(TABE.id()),
                                 "layout", None) is not None, 10))

elif ROUTE == "pwfocus-kinds":
    # pwfocus (the C4-C5 review's F2): through 4213's real loader, a tab's
    # and a widget's activations reach T1 and F's field -- view_kind
    # answers kinds here, and the record follows the focus.
    core = live()
    kinds = (core.findui.view_kind(TAB1), core.findui.view_kind(WIN.input_view))
    check("view_kind: a tab is a tab, the input panel's view a widget",
          kinds == ("tab", "widget"), kinds)
    WIN.input_view._w = WIN                 # the widget, in its window now
    WIN.input_view.sheet_id = lambda: 0
    sublime_plugin.on_activated(WIN.input_view.id())
    held = core.findui.focused_widget(WIN)
    sublime_plugin.on_activated(TAB1.id())
    check("F's field: set by the widget's activation, cleared by the tab's",
          held == WIN.input_view.id()
          and core.findui.focused_widget(WIN) is None,
          (held, core.findui.focused_widget(WIN)))
    WIN.input_view._w = None

elif ROUTE == "retired-timer":
    # A scheme settle armed (a Preferences change), then a reload (R-boot):
    # the stopped generation's _settle never runs (G-7); else it restyles.
    V0 = live().viewer
    fired = []
    V0.restyle_all = lambda *a, **k: fired.append(1)
    stamp = V0._scheme_fired
    V0.preferences_changed()
    reload_boot()
    settle(loaded)
    sublime.drain_delayed(200)
    sublime.drain()
    check("the stopped generation's settle never ran",
          fired == [] and V0._scheme_fired == stamp,
          (fired, stamp, V0._scheme_fired))

elif ROUTE == "host-find-mark":
    # The fallback find prompt up, in the window's one input view; a reload
    # (R-boot): shutdown() takes the prompt's mark off that view (round-2
    # F1). Escape -- the old prompt's, inert -- then Go to Line: its Enter
    # reaches it.
    live().findui.bar_for(WIN, create=True).open(
        TAB1, live().viewer.VIEWERS[TAB1.id()], "x")
    check("the prompt's mark is on the input view",
          WIN.input_view.settings().get("pdf_pane_find_prompt") is True)
    reload_boot()
    settle(loaded)
    check("after the reload the input view wears no prompt mark",
          WIN.input_view.settings().get("pdf_pane_find_prompt") is None)
    WIN.escape()
    went = []
    WIN.show_input_panel("Line:", "", went.append, None, None)
    check("Go to Line's Enter reaches it", WIN.enter("5") and went == ["5"],
          went)

elif ROUTE == "host-late-line":
    # Go to page asked before a reload and answered after it: the K-8 line,
    # once (his action did nothing). The stopped generation's own timers --
    # a settle armed, its ticks -- say nothing (round-2 F2 (b)).
    LATE = live().host.LATE
    live().pdfpane.PdfPaneGotoPageCommand(TAB1).run(None)
    check("Go to page is up", WIN.panel is not None
          and WIN.panel["caption"].startswith("Go to page"),
          WIN.panel and WIN.panel["caption"])
    live().viewer.preferences_changed()     # a timer no action waits for
    reload_boot()
    settle(loaded)
    del STATUS[:]
    sublime.drain_delayed(200)
    sublime.drain()
    check("the stopped generation's timers say nothing", LATE not in STATUS,
          STATUS)
    WIN.enter("2")
    check("Go to page's answer says the K-8 line, once",
          STATUS.count(LATE) == 1, STATUS)

    # Review F6: his own actions' work, done on its thread, its delivery
    # waiting in the UI queue when a reload comes. (A worker still running
    # then ends at its stopped generation's scratch folder, G-5: it never
    # delivers.) Each worker is held back here, run, and then the reload.
    def held_workers(core):
        works = []
        core.pdfpane.threading = types.SimpleNamespace(
            Thread=lambda target, daemon=True: types.SimpleNamespace(
                start=lambda: works.append(target)))
        return works

    def late(work):
        del STATUS[:]
        work()                  # done; its delivery waits in the UI queue
        reload_boot()           # and the reload comes before it runs
        settle(loaded)
    E = encrypted("e.pdf")
    OLD = live()
    works, opened = held_workers(OLD), []
    OLD.pdfpane.unlock(WIN, E, lambda pw: opened.append(pw))
    sublime.drain()                          # with_backend's answer
    late(works[0])
    check("unlock's probe answer after a reload: K-8, nothing opened",
          STATUS.count(LATE) == 1 and not opened and WIN.panel is None,
          (STATUS, opened))
    OLD = live()
    works = held_workers(OLD)
    OLD.pdfpane.PdfPaneExtractTextCommand(TAB2).run(None)
    tabs = len(WIN.views())
    late(works[0])
    check("Copy as text's result after a reload: K-8, no tab made",
          STATUS.count(LATE) == 1 and len(WIN.views()) == tabs, STATUS)
    OLD = live()
    works = held_workers(OLD)
    png = os.path.join(FILES, "page.png")
    OLD.pdfpane.PdfPaneExportPngCommand(TAB2)._export(
        OLD.viewer.VIEWERS[TAB2.id()], 1, png)
    late(works[0])
    check("an export after a reload: its own line (written), not K-8",
          "PdfPane: wrote %s" % png in STATUS and LATE not in STATUS
          and os.path.exists(png), STATUS)

elif ROUTE == "late-callback":
    # Late calls of the stopped generation's makers, after a reload: a
    # queued open (its timer) makes nothing, silently; a direct call makes
    # nothing and says the K-8 line (G-1'', the belt under host.py).
    OLD = live()
    LATE = OLD.host.LATE
    TABS3, P3 = raw_pdf("s.pdf")
    TABS3.settings().set("pdf_pane_path", P3)     # keyed, no Viewer
    reload_boot()
    settle(loaded)
    made = []
    real_new = Window.new_file
    Window.new_file = lambda self, flags=0, syntax="": (
        made.append(1), real_new(self))[1]
    del STATUS[:]
    OLD.viewer.open_pdf(WIN, P3)
    sublime.drain()
    sublime.drain()
    check("a queued open of the stopped generation makes nothing, silently",
          not made and LATE not in STATUS, (made, STATUS))
    OLD.viewer.VIEWERS.pop(TABS3.id(), None)
    OLD.viewer._open_pdf(WIN, P3, False, None)
    OLD.viewer.attach(TABS3)
    Window.new_file = real_new
    check("its makers called directly make nothing",
          not made and not OLD.viewer.VIEWERS, (made, OLD.viewer.VIEWERS))
    check("and say the K-8 line, each", STATUS.count(LATE) == 2, STATUS)

elif ROUTE == "note-retired":
    # A note panel answered after a reload, and another cancelled after a
    # second one: his text goes to the console with the note line, once
    # each; no panel opens again (G-3'').
    note_panel(TAB1, "first words")
    reload_boot()
    settle(loaded)
    del STATUS[:]
    said = console(lambda: WIN.enter())
    check("Enter after the reload: his text in the console, once",
          said.count('"first words"') == 1, said)
    check("with the note line, and no panel opened again",
          STATUS.count(live().host.LATE_NOTE) == 1 and WIN.panel is None,
          (STATUS, WIN.panel))
    note_panel(TAB1, "second words")
    reload_boot()
    settle(loaded)
    del STATUS[:]
    said = console(WIN.escape)
    check("Escape after the reload: his text in the console, once",
          said.count('"second words"') == 1, said)
    check("with the note line, and no panel opened again",
          STATUS.count(live().host.LATE_NOTE) == 1 and WIN.panel is None,
          (STATUS, WIN.panel))
    check("and no note was made", not TAB1.settings().get(
        "pdf_pane_pending"), TAB1.settings().get("pdf_pane_pending"))
    # A refused commit reopens the panel with what he typed (his 2026-10-24
    # decision), text that is nowhere else; then a reload, and Escape: that
    # text goes to the console (the baseline is the note's saved text, here
    # a new note's nothing, never the panel's initial text).
    note_panel(TAB1, "reopened words")
    live().viewer._reading[TAB1.buffer_id()] = (1, 2, 3, 4)  # held: refused
    WIN.enter()
    sublime.drain()
    check("the commit refused, the panel reopened with his text",
          WIN.panel is not None and WIN.panel["text"] == "reopened words",
          WIN.panel and WIN.panel["text"])
    live().viewer._reading.pop(TAB1.buffer_id(), None)
    reload_boot()
    settle(loaded)
    said = console(WIN.escape)
    check("Escape after the reload: the reopened text in the console, once",
          said.count('"reopened words"') == 1, said)

elif ROUTE == "host-typed-after":
    # A note panel open across an off: what he types after the unload is
    # his too, and the panel that replaces it after the on prints it
    # (round-2 F3).
    note_panel(TAB1, "BEFORE")
    off()
    WIN.type("BEFORE AFTER")                # typed while PdfPane is off
    reload_boot()
    settle(loaded)
    said = console(lambda: WIN.show_input_panel("Line:", "", None, None,
                                                None))
    check("the replaced note panel printed what was typed after the unload",
          '"BEFORE AFTER"' in said, said)

elif ROUTE == "adopted-late":
    # Design 2.8, C1 i, on both orders, as the take-over left them (its
    # design 2.1 (2), 2.3): (1) A .pdf read while discovery runs is taken
    # over at its on_load -- closed, PdfPane's own tab keyed in its place,
    # nothing blanked or cleared -- and the tab waits for discovery; a
    # reload stops that generation, and the new one's rebuild attaches it:
    # one Viewer, on that tab. (2) One whose prompt he cancelled stays,
    # keyed, and is the kept tab it is across a reload: asked while in front
    # (2.8, T1, his Escape's decline ending with the generation), and in no
    # other way. (3) One that fails comes back as Sublime's view, declined,
    # and no load begins it again.
    def taken(path, raw):
        """The tab that took `raw` over: keyed for `path`, not `raw`."""
        found = [v for v in WIN.views() if v is not raw and v.valid
                 and v.settings().get("pdf_pane_path") == path]
        return found[0] if len(found) == 1 else None

    V0 = live().viewer
    raw, P3 = raw_pdf("late.pdf")
    with V0._discovery_lock:
        V0._backend = V0._backend_error = None
    sublime_plugin.on_load(raw.id())
    sublime.drain()
    tab = taken(P3, raw)
    check("taken over at its on_load: closed, a tab keyed in its place, "
          "nothing cleared; it waits for discovery", tab is not None
          and not raw.valid and raw.cleared == 0
          and not raw.settings().get("pdf_pane_path")
          and len(V0._discovery_waiters) == 1,
          (tab, raw.valid, V0._discovery_waiters))
    tab = tab or raw
    reload_boot()
    check("the new generation attaches it: one Viewer, on that tab", settle(
        lambda: loaded_tab(tab), 20)
        and [v.view.id() for v in live().viewer.VIEWERS.values()
             if v.path == P3] == [tab.id()], tab.valid)
    # Off and on, a loaded taken tab: a keyed, named buffer, so the detach
    # applies, and the name comes back (2.8).
    off()
    check("off: the taken tab is detached", detached(tab, P3),
          (tab.file_name(), tab.name()))
    reload_boot()
    check("on: given back, its Viewer the same view's", given_back(tab, P3)
          and settle(lambda: loaded_tab(tab), 20), tab.file_name())
    raw_e, E = raw_pdf("e.pdf")
    os.unlink(E)
    encrypted("e.pdf")
    WIN.front = raw_e
    sublime_plugin.on_load(raw_e.id())
    tab_e = taken(E, raw_e) or raw_e
    WIN.front = tab_e                       # the tab in its place, in front
    check("e.pdf is asked in place, in front", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10), WIN.panel and WIN.panel["caption"])
    WIN.escape()
    check("Escape keeps the tab", tab_e.valid and tab_e is not raw_e)
    WIN.front = None
    # Up to 5 s for a prompt: a re-ask would come from its probe's thread.
    said = console(lambda: (reload_boot(), settle(loaded), settle(
        lambda: WIN.panel is not None, 5)))
    check("after a reload, not in front: the kept e.pdf is not asked",
          WIN.panel is None and "password to e.pdf" not in said
          and tab_e.settings().get("pdf_pane_path") == E,
          WIN.panel and WIN.panel["caption"])
    WIN.front = tab_e
    reload_boot()
    check("Escape in front, then a reload: in front, it is asked again", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"], 10)
        and tab_e.valid, WIN.panel and WIN.panel["caption"])
    WIN.escape()
    WIN.front = None
    raw_x, PX = raw_pdf("broken.pdf")
    plant_not_a_pdf(PX, "this is not a PDF\n")
    holder = []
    said = console(lambda: (sublime_plugin.on_load(raw_x.id()),
                            holder.append(taken(PX, raw_x)), settle(
        lambda: holder[0] is not None and not holder[0].valid, 10)))
    reopened = [v for v in WIN.views() if v.file_name() == PX]
    check("a failed take-over says why, and Sublime's view comes back, "
          "declined", "could not open" in said and "broken.pdf" in said
          and not raw_x.valid and holder[0] is not None
          and not holder[0].valid and len(reopened) == 1
          and reopened[0].settings().get("pdf_pane_declined"), said[-300:])
    sublime_plugin.on_load(reopened[0].id())
    said = console(lambda: (reload_boot(), settle(loaded), settle(
        lambda: False, 5)))             # 5 s for a second attempt to say so
    check("its first read and the next load leave it alone",
          "broken.pdf" not in said
          and not reopened[0].settings().get("pdf_pane_path"), said[-300:])

elif ROUTE == "host-failed-start":
    # y_sweep raises at a start (R-boot'): that generation is stopped (its
    # host retired), so no timer of it runs, and a .pdf opened then stays
    # Sublime's: nothing blanks what nothing would attach. Its save hooks
    # are listener methods and still guard (round-2 F4).
    plant("core/pdfpane.py", "    V.y_sweep()\n",
          "    V.y_sweep()\n    raise RuntimeError('planted: y_sweep raises')\n")
    edit_boot("an edit")
    reload_boot()
    core = live()
    check("the start raised: its generation is retired",
          core is not None and core.host.retired,
          core and core.host.retired)
    fired = []
    core.viewer.restyle_all = lambda *a, **k: fired.append(1)
    core.viewer.preferences_changed()
    raw, P3 = raw_pdf("y.pdf")
    sublime_plugin.on_load(raw.id())
    for _ in range(20):
        sublime.drain()
        sublime.drain_delayed(20)
        time.sleep(0.05)
    check("a timer of that generation does nothing", fired == [], fired)
    check("a .pdf opened then stays Sublime's, unkeyed, not cleared",
          raw.valid and not core.viewer.VIEWERS and not raw.cleared
          and not raw.settings().get("pdf_pane_path"),
          list(core.viewer.VIEWERS))
    TAB1.retarget(P1)                       # named at its PDF again
    TAB1.dirty = True
    before = sha(P1)
    save(TAB1)
    check("its save hooks still guard: v.pdf unchanged", sha(P1) == before,
          sha(P1))
    # The removal design's control (RM-CLOSE-EVENTS, speccheck 3): the five
    # hooks a removal gates are keyed to host.removed, never to `retired`,
    # so an activation after a start that raised runs as today. Revert: the
    # gate keyed to `retired` -> red.
    ran = []
    real_y = core.viewer.y_everywhere
    core.viewer.y_everywhere = lambda view: (ran.append(view.id()),
                                             real_y(view))[1]
    sublime_plugin.on_activated(TAB2.id())
    core.viewer.y_everywhere = real_y
    check("an activation after the failed start runs as today",
          ran == [TAB2.id()], ran)

elif ROUTE == "host-token-fresh":
    # A forget that leaves core/host.py in sys.modules (planted: boot's
    # list of core's modules skips it): the next load would import core/
    # over the stopped generation's host, its GENERATION and its retired
    # flag. That load is a core that did not import (round-2 F7).
    plant("boot.py", 'if name == CORE or name.startswith(CORE + ".")}',
          'if (name == CORE or name.startswith(CORE + "."))\n'
          '            and name != CORE + ".host"}')
    reload_boot()                           # R-boot': the planted boot loads
    check("the planted boot.py starts a core", settle(loaded))
    host = live().host
    reload_boot()                           # its forget leaves host behind
    check("the stopped generation's host.py is still in sys.modules",
          sys.modules.get(PKG + ".core.host") is host)
    check("the load refused it: no core", live() is None)
    check("for that reason", "is a stopped generation's" in boot()._error,
          boot()._error.strip().splitlines()[-1:])
    check("every tab detached", detached(TAB1, P1) and detached(TAB2, P2),
          [(t.file_name(), t.name()) for t in TABS])
    check("and it says so", any("did not import" in m for m in STATUS),
          STATUS[-1:])

elif ROUTE == "scratch-three":
    # Three reloads (R-boot x3), each generation using its scratch folder:
    # one live folder at the end; each stopped generation's lock closed and
    # its folder gone (G-5).
    def folders():
        return sorted(n for n in os.listdir(tempfile.gettempdir())
                      if n.startswith("pdfpane-mutool-"))
    live().renderer.scratch_folder()
    locks = []
    for _ in range(3):
        locks.append(live().renderer._scratch[1])
        reload_boot()
        settle(loaded)
        live().renderer.scratch_folder()
    check("three reloads leave one live scratch folder",
          len(folders()) == 1, folders())
    check("each stopped generation's lock is closed",
          all(lock.closed for lock in locks), [l.closed for l in locks])

elif ROUTE == "leak-reload":
    # Sublime's reload of boot.py (R-boot): the stopped generation is
    # collected, its exit's cleanup included (G-5: atexit held the
    # renderer's).
    import weakref
    OLD_CORE.renderer.scratch_folder()      # its exit's cleanup registered
    # The modules, and a function of each: a function holds its module's
    # dict, which outlives the module object (atexit holding one keeps
    # the dict, not the module).
    refs = [(what, weakref.ref(thing)) for what, thing in (
        ("viewer module", OLD_CORE.viewer),
        ("pdfpane module", OLD_CORE.pdfpane),
        ("renderer module", OLD_CORE.renderer),
        ("host module", OLD_CORE.pdfpane.sublime),
        ("viewer.shutdown", OLD_CORE.viewer.shutdown),
        ("pdfpane.plugin_loaded", OLD_CORE.pdfpane.plugin_loaded),
        ("renderer._drop_scratch", OLD_CORE.renderer._drop_scratch),
        ("host.set_timeout", OLD_CORE.pdfpane.sublime.set_timeout))]
    del OLD_CORE
    reload_boot()
    settle(loaded)
    time.sleep(0.5)
    for _ in range(3):
        sublime.drain()
        sublime.drain_delayed(50)
        gc.collect()
    for name, ref in refs:
        check("the old generation's %s is collected" % name,
              ref() is None)
        if ref() is not None:
            for r in gc.get_referrers(ref()):
                if type(r).__name__ != "frame":
                    print("  <-", type(r).__name__, (list(r)[:6] if
                          isinstance(r, dict) else getattr(
                              r, "__qualname__", ""))[:150])

elif ROUTE == "c4-closed-writes":
    # C4 (G-2): a closed Viewer writes nothing -- not the buffer, the
    # phantoms, the mirror or the viewport -- whoever calls it late.
    viewer = live().viewer.VIEWERS[TAB1.id()]
    viewer.close()
    wrote = []
    TAB1.run_command = lambda n, a=None: wrote.append(("command", n))
    TAB1.set_viewport_position = lambda p, a=True: wrote.append("viewport")
    real_set = TAB1.settings().set
    TAB1.settings().set = lambda k, v: (wrote.append(("setting", k)),
                                        real_set(k, v))
    viewer.ps.update = lambda phantoms: wrote.append("phantoms")
    viewer.tab_place.anchor = (0, 0.5)
    viewer.buffer_is_ours = lambda: False   # as if Sublime replaced it
    # A worker started for it: reload's geometry subprocess.
    V0 = live().viewer
    real_threading = V0.threading
    V0.threading = types.SimpleNamespace(
        Thread=lambda **k: types.SimpleNamespace(
            start=lambda: wrote.append("a worker")))
    try:
        for name in ("apply_phantoms", "_save_pending", "reload",
                     "write_buffer", "ensure_buffer", "rebuild_buffer",
                     "restore_anchor", "_follow_rewrite"):
            try:
                getattr(viewer, name)()
            except Exception as e:
                wrote.append((name, "raised", repr(e)[:60]))
    finally:
        V0.threading = real_threading
    check("a closed Viewer writes nothing, and starts nothing", wrote == [],
          wrote)


elif ROUTE == "c4-close-raises":
    # F5': close() sets its delivery gates first, then takes down what
    # Sublime calls back into -- the phantoms, the tab's settings callback
    # -- each on its own; a raise in what follows (save_places here) leaves
    # neither up.
    V0 = live().viewer
    viewer = V0.VIEWERS[TAB1.id()]
    erased, unwatched = [], []
    # The pages go by the key, through the one eraser (the apply_phantoms
    # CPU fix, B-6), and the record empties.
    real_erase = viewer._erase_through_the_buffer
    viewer._erase_through_the_buffer = lambda: (erased.append("by key"),
                                                real_erase())[1]
    real_unwatch = V0._unwatch_tab
    V0._unwatch_tab = lambda view: (unwatched.append(view.id()),
                                    real_unwatch(view))
    def failing():
        raise RuntimeError("planted: save_places raises")
    V0.save_places = failing
    try:
        viewer.close()
    except RuntimeError as e:
        say("  close raised (shutdown prints it)", e)
    check("the Viewer is closed for every delivery",
          viewer._closed and TAB1.id() not in V0.VIEWERS)
    check("its phantoms were taken down", erased == ["by key"]
          and viewer.page_record() == [], erased)
    check("and the tab's settings callback", unwatched == [TAB1.id()],
          unwatched)


# ======================================== step 3: a save open across a reload

elif ROUTE == "stuck-diverted":
    # RS-gap's writable shape: a vouched reload (boot.py saved earlier in
    # the same Save All) inside v.pdf's diverted save. The pre's flush wrote
    # the mark into v.pdf, Sublime's page lines land in the decoy, and the
    # tab is left there, stuck: no Viewer, never retargeted by the new
    # generation (S-4), S-6's "close this tab" line and caption. Its post,
    # which reaches the new generation, finds no record.
    add_mark(TAB1)
    marks_before = annotations(P1)
    state = {}

    def inside():
        sublime_plugin.reload_plugin(PKG + ".boot")
        state["retargets"] = len(TAB1.retargets)
    save(TAB1, inside)
    settle(lambda: loaded_tab(TAB2))
    sublime.drain()
    name = TAB1.file_name()
    say("  v.pdf's tab", (name, TAB1.name(), mark_of(TAB1)))
    check("the pre wrote the mark into v.pdf", pdf_head(P1)
          and annotations(P1) > marks_before, annotations(P1))
    check("the tab rests at its decoy", name is not None and os.path.basename(
        name).startswith("pdfpane-save-"), name)
    check("Sublime's page lines went to the decoy, not v.pdf",
          (TAB1.id(), name) in WRITTEN and (TAB1.id(), P1) not in WRITTEN,
          WRITTEN)
    check("stuck: no Viewer, its line, no caption", is_stuck(TAB1, P1),
          (TAB1.name(), TAB1.get_status("pdfpane_err")))
    check("the line says to close it: its marks are written",
          "close this tab and open the PDF again"
          in TAB1.get_status("pdfpane_err"))
    check("never retargeted by the new generation",
          len(TAB1.retargets) == state["retargets"],
          TAB1.retargets[state["retargets"]:])
    check("its mark: a dead generation's, resting at the decoy",
          mark_of(TAB1)[1] != live().host.GENERATION
          and mark_of(TAB1)[2:] == [name], mark_of(TAB1))

elif ROUTE == "stuck-held":
    # A read-only marked v.pdf: IX refuses it under PdfPane's own hold,
    # named at the PDF, and the reload (R-boot) comes inside. No unload
    # closes a hold (S-3: C-32's belt is gone); it stays open until the
    # process exits. v.pdf unchanged; the tab stuck at v.pdf, its line the
    # "restart" one (a mark unwritten).
    fake_holds()
    add_mark(TAB1)
    held_on(TAB1)
    before = sha(P1)
    state = {}

    def inside():
        state["held"] = dict(HELD)
        sublime_plugin.reload_plugin(PKG + ".boot")
        keep_fake_holds()
        state["after"] = dict(HELD)
    save(TAB1, inside)
    settle(lambda: loaded_tab(TAB2))
    sublime.drain()
    say("  holds inside / after the unload / now", (state["held"],
                                                   state["after"], HELD))
    check("IX held v.pdf inside the save", list(state["held"].values())
          == [P1], state["held"])
    check("the unload closed no hold", state["after"] == state["held"]
          and not RELEASED, (state["after"], RELEASED))
    check("nor the post: it stays held until the process exits",
          HELD == state["held"], HELD)
    check("v.pdf unchanged", sha(P1) == before, sha(P1))
    check("the tab stuck at v.pdf", TAB1.file_name() == P1
          and is_stuck(TAB1, P1), (TAB1.file_name(), TAB1.name()))
    check("its line: restart to save the mark",
          "restart Sublime to save its 1 mark(s)"
          in TAB1.get_status("pdfpane_err"), TAB1.get_status("pdfpane_err"))
    check("its mark rests at the name Sublime gave it, exactly",
          mark_of(TAB1)[2:] == [TAB1.file_name()], mark_of(TAB1))

elif ROUTE == "x-stuck-then-off":
    # REVIEW-1 F7: a vouched reload inside v.pdf's diverted save, then an
    # off, then Save All: the stuck tab was never attached or retargeted,
    # so it is still at its decoy and v.pdf is as it was (at step 2 alone,
    # 7 bytes over it).
    add_mark(TAB1)
    save(TAB1, inside=lambda: sublime_plugin.reload_plugin(PKG + ".boot"))
    settle(lambda: loaded_tab(TAB2))
    before = sha(P1)
    moved = retargets_across([TAB1], off)[TAB1.id()]
    say("  off: name, caption", (TAB1.file_name(), TAB1.name()))
    check("the off: no retarget of the stuck tab (K-2)", moved == [], moved)
    check("the stuck tab is still at its decoy, or nameless",
          decoy_or_none(TAB1.file_name()), TAB1.file_name())
    TAB1.dirty = True
    save_all()
    check("off after a stuck save: Save All leaves v.pdf as it was",
          sha(P1) == before, sha(P1))

elif ROUTE == "stuck-save":
    # S-5 (A'''), every route, each twice, on a held, a decoy, a T-child
    # and a 15b tab (planted as their dead generation leaves them). The
    # ctrl+s key starts no save and says S-6's line; File > Save, Save All
    # and an API Save As (onto another name, and onto v.pdf) reach S-5's
    # branch where Sublime saves at all -- a tab at REFUSAL gets RC-S's
    # dialog instead, no hook -- and each refused save rests the tab back at
    # its resting name, never at a target; nothing is created, v.pdf is
    # unchanged, and the foreign mark is still there after the second.
    fake_holds()
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    decoy = os.path.join(tempfile.gettempdir(), "pdfpane-save-planted.txt")
    with open(decoy, "w") as f:
        f.write("\n" * 7)
    P3 = os.path.join(FILES, "t-child.pdf")
    P4 = os.path.join(FILES, "fifteen-b.pdf")
    for path in (P3, P4):
        shutil.copy(os.path.join(FIX, "outline.pdf"), path)
    TAB3, TAB4 = View(WIN, P3), View(WIN, P4)
    live().viewer.rebuild_views()
    settle(lambda: all(loaded_tab(t) for t in (TAB1, TAB2, TAB3, TAB4)))
    for tab in (TAB1, TAB3, TAB4):
        add_mark(tab)                   # unwritten: the mirror holds it
    HELD[8001] = P1                     # the dead generation's hold
    kinds = [("held", TAB1, P1, P1), ("decoy", TAB2, decoy, decoy),
             ("T-child", TAB3, REFUSAL, REFUSAL),
             ("15b", TAB4, REFUSAL, REFUSAL)]
    for kind, tab, at, resting in kinds:
        plant_stuck(tab, at, resting)
    TAB2.dirty = False                  # its marks were written by the pre
    taken = count_stuck_saves()
    notes = View(WIN, None)
    notes._file = os.path.join(FILES, "notes.txt")
    before = sha(P1)
    target = os.path.join(FILES, "t.pdf")

    def foreign(tab):
        mark = mark_of(tab)
        return mark is not None and mark[1] == "a dead generation"
    for kind, tab, at, resting in kinds:
        pdf = tab.settings().get("pdf_pane_path")
        for time_ in ("first", "second"):
            if time_ == "first" and at != REFUSAL:
                # (0) a File > Save before any other arm: S-5's pre ends at
                # REFUSAL in both modes (K-CAP: no caption in it at all).
                tab.dirty = tab is not TAB2
                at_pre_end = []
                save(tab, lambda: at_pre_end.append(tab.file_name()))
                check("%s, the first File > Save: S-5's pre ends at "
                      "REFUSAL, then rests at %s" % (
                          kind, os.path.basename(resting)),
                      at_pre_end == [REFUSAL] and tab.file_name() == resting,
                      (at_pre_end, tab.file_name()))
            # (1) the key
            del taken[:]
            del STATUS[:]
            live().pdfpane.PdfPaneRefuseSaveCommand(tab).run(None)
            check("%s, ctrl+s (%s): no save, S-6's line" % (kind, time_),
                  not taken and STATUS and "when PdfPane reloaded"
                  in STATUS[-1] and tab.file_name() == at,
                  (taken, STATUS[-1:]))
            # (2) File > Save
            del taken[:]
            tab.dirty = tab is not TAB2
            save(tab)
            check("%s, File > Save (%s): %s; rests at %s" % (
                kind, time_, "RC-S's dialog" if at == REFUSAL else
                "S-5 refused it", os.path.basename(resting)),
                taken == ([] if at == REFUSAL else [tab.id()])
                and tab.file_name() == resting, (taken, tab.file_name()))
            # (3) Save All, the other file dirty
            del taken[:]
            notes.dirty = True
            tab.dirty = tab is not TAB2
            save_all()
            check("%s, Save All (%s): the other file saved, this one not "
                  "written; rests at %s" % (kind, time_,
                                            os.path.basename(resting)),
                  (notes.id(), notes.file_name()) in WRITTEN
                  and (tab.id(), pdf) not in WRITTEN
                  and tab.file_name() == resting, (taken, tab.file_name()))
            # (4) an API Save As, onto another name and onto v.pdf
            for onto in (target, pdf):
                del taken[:]
                tab.retarget(onto)      # Sublime renames before the pre
                tab.dirty = True
                save(tab)
                check("%s, Save As onto %s (%s): S-5 refused it; rests at "
                      "%s, never at the target" % (
                          kind, os.path.basename(onto), time_,
                          os.path.basename(resting)),
                      taken == [tab.id()] and tab.file_name() == resting
                      and (onto == resting or tab.file_name() != onto),
                      (taken, tab.file_name()))
            check("%s (%s): still stuck, the foreign mark there" % (
                kind, time_), foreign(tab) and tab.id() not in
                live().viewer.VIEWERS, mark_of(tab))
    check("nothing created: no t.pdf, no REFUSAL folder",
          not os.path.exists(target) and not os.path.isdir(
              os.path.dirname(REFUSAL)))
    check("v.pdf unchanged", sha(P1) == before, sha(P1))
    check("no page lines anywhere but the decoy and notes.txt", all(
        path in (decoy, notes.file_name()) for _vid, path in WRITTEN),
        WRITTEN)
    # Review F2 (b): a post whose record died with its generation (a reload
    # inside the tab's own refused save) puts it back at its resting name.
    plant_stuck(TAB2, REFUSAL, decoy)
    sublime_plugin.on_post_save(TAB2.id())
    sublime.drain()
    check("a post with no record: back at its resting name (the decoy)",
          TAB2.file_name() == decoy, TAB2.file_name())
    # The belt: a held tab whose hold is gone rests at REFUSAL.
    del HELD[8001]
    TAB1.dirty = True
    save(TAB1)
    check("held, its hold gone: the put-back's holds() refuses v.pdf; at "
          "REFUSAL", TAB1.file_name() == REFUSAL, TAB1.file_name())

elif ROUTE == "stuck-a2":
    # The A'' attack's findings, each an arm (attack-a2.md, F1-F5).
    fake_holds()
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    decoy = os.path.join(tempfile.gettempdir(), "pdfpane-save-planted.txt")
    with open(decoy, "w") as f:
        f.write("\n" * 7)
    # (1) F1: a Save As onto v.pdf from a stuck decoy tab, while a reader
    # that denies deletes (holds() True) has v.pdf open: back at its decoy,
    # never at v.pdf -- the resting name is the ledger's, not the first
    # stuck answer's. Then the reader closes, an off, and Save All: v.pdf
    # unchanged.
    # A decoy-stuck tab is clean, scratch, mirror 0: a record still
    # "diverted" at the unload had nothing unwritten, and nothing after it
    # can unscratch it (§18.12 "After SG3 sitting 1"; R-9 6/6 on the real
    # route). A dirty one is an unreal fixture: it invents a C (RP-1 (b)'s
    # shape) that no route produces.
    def decoy_stuck(tab):
        for view in tab.buffer().views():
            view.dirty, view.scratch = False, True
            view.settings().erase("pdf_pane_pending")
        check("the decoy-stuck tab: clean, scratch, mirror 0",
              not tab.is_dirty() and tab.is_scratch()
              and live().viewer.unwritten(tab) == 0,
              (tab.is_dirty(), tab.is_scratch(),
               live().viewer.unwritten(tab)))
    plant_stuck(TAB1, decoy, decoy)
    decoy_stuck(TAB1)
    READERS.add(P1)
    before = sha(P1)
    TAB1.retarget(P1)
    save(TAB1)
    check("(1) F1: a Save As onto v.pdf, a reader holding it: back at the "
          "decoy", TAB1.file_name() == decoy, TAB1.file_name())
    READERS.discard(P1)
    off()
    TAB1.dirty = True
    save_all()
    check("(1) F1: then an off and Save All: v.pdf unchanged",
          sha(P1) == before, sha(P1))
    reload_boot()
    settle(lambda: loaded_tab(TAB2))
    fake_holds()
    # (3) F2: a mark of two items rests at REFUSAL.
    TAB2.dirty = True
    plant_stuck(TAB2, decoy, None)
    save(TAB2)
    check("(3) F2: a two-item mark rests at REFUSAL",
          TAB2.file_name() == REFUSAL, TAB2.file_name())
    # (4) F4: the recorded string is file_name() exactly, and holds() asks
    # that string: a held tab whose name Sublime spells otherwise than
    # pdf_pane_path rests at that spelling, held.
    spelled = os.path.join(FILES, ".", "v.pdf")
    HELD[8002] = spelled
    plant_stuck(TAB1, spelled, spelled)
    TAB1.dirty = True
    save(TAB1)
    check("(4) F4: back at Sublime's own spelling, which holds() was asked",
          TAB1.file_name() == spelled, TAB1.file_name())
    del HELD[8002]
    # (5) F5: the old save's post arriving after the stuck pre ends the
    # stuck record early: its put-back runs while the stuck write is in
    # flight. Nothing reaches v.pdf, and the tab is still stuck.
    plant_stuck(TAB1, decoy, decoy)
    decoy_stuck(TAB1)
    before = sha(P1)
    save(TAB1, inside=lambda: sublime_plugin.on_post_save(TAB1.id()))
    check("(5) F5: an old post inside the stuck save: v.pdf unchanged, the "
          "tab at its decoy", sha(P1) == before and TAB1.file_name()
          == decoy, (sha(P1), TAB1.file_name()))
    check("(5) F5: and still stuck", mark_of(TAB1) is not None
          and mark_of(TAB1)[1] == "a dead generation", mark_of(TAB1))
    # (2) F1 under F1-ii: a writer holds c.pdf, so a save open at the
    # reload is the T-child from its pre -- at REFUSAL already -- and the
    # reload retargets nothing (K-2); the mark rests at REFUSAL, and so does
    # its next save, c.pdf unchanged. (Was S-9's retarget planted to raise
    # on a 15b save: both are gone.)
    DENIED.add(P2)
    V = live().viewer
    for v in TAB2.buffer().views():
        v.settings().erase("pdf_pane_save_open")
    TAB2.retarget(P2)
    live().viewer.attach(TAB2)
    settle(lambda: loaded_tab(TAB2))
    V.VIEWERS[TAB2.id()].note_at(1, 50.0, 50.0, "a note")
    TAB2.dirty = True
    TAB2.settings().set("atomic_save", False)

    def failing(*a, **k):
        raise OSError("planted: another program holds it")
    V.VIEWERS[TAB2.id()].flush_pending = failing
    live().savenet.why_unwritable = lambda *a, **k: "held"
    state = {}

    def inside():
        state["pre"] = TAB2.file_name()
        state["moved"] = retargets_across([TAB2], lambda: (
            sublime_plugin.reload_plugin(PKG + ".boot")))[TAB2.id()]
        state["at"], state["mark"] = TAB2.file_name(), mark_of(TAB2)
    save(TAB2, inside)
    DENIED.discard(P2)                  # the other program closes
    sublime.drain()
    check("(2) F1-ii: the T-child, at REFUSAL from its pre; the reload "
          "retargeted nothing (K-2)", state["pre"] == REFUSAL
          and state["at"] == REFUSAL and state["moved"] == [],
          (state["pre"], state["at"], state["moved"]))
    check("(2) F1-ii: its mark rests at REFUSAL",
          state["mark"][2:] == [REFUSAL], state["mark"])
    before2 = sha(P2)
    TAB2.dirty = True
    save(TAB2)
    check("(2) F1-ii: its next save rests at REFUSAL, c.pdf unchanged",
          TAB2.file_name() == REFUSAL and sha(P2) == before2,
          (TAB2.file_name(), sha(P2)))

elif ROUTE == "stuck-clone":
    # v.pdf split -- a keyed twin, with a Viewer of its own -- and the
    # reload inside its diverted save: the mark is on every view of the
    # buffer, so both are stuck, and the twin still is once the original
    # has closed with no hook and the next load rebuilds it (S-1, S-4).
    clone = View(WIN, P1, buf=TAB1.buf)
    live().viewer.rebuild_views()
    settle(lambda: loaded_tab(clone))
    add_mark(TAB1)
    save(TAB1, inside=lambda: sublime_plugin.reload_plugin(PKG + ".boot"))
    settle(lambda: loaded_tab(TAB2))
    sublime.drain()
    check("both views carry the dead generation's mark",
          mark_of(TAB1) is not None and mark_of(clone) == mark_of(TAB1),
          (mark_of(TAB1), mark_of(clone)))
    check("both stuck", is_stuck(TAB1, P1) and is_stuck(clone, P1),
          (TAB1.name(), clone.name()))
    TAB1.close()                        # with no hook
    reload_boot()
    settle(lambda: loaded_tab(TAB2))
    sublime.drain()
    check("the original gone, the twin is still stuck at the next load",
          is_stuck(clone, P1), (clone.name(), clone.id() in
                                live().viewer.VIEWERS))

elif ROUTE == "stuck-handover":
    # The stuck original closed (its hooks run): its clone is the heir, and
    # carries the mark (_give_keys), so it is stuck too, with its line.
    clone = View(WIN, None, buf=TAB1.buf)
    clone._file = TAB1.file_name()
    add_mark(TAB1)
    save(TAB1, inside=lambda: sublime_plugin.reload_plugin(PKG + ".boot"))
    settle(lambda: loaded_tab(TAB2))
    clone.settings().erase("pdf_pane_save_open")     # the original's only
    sublime_plugin.on_pre_close(TAB1.id())
    TAB1.close()
    sublime_plugin.on_close(TAB1.id())
    sublime.drain()
    say("  heir", (clone.settings().get("pdf_pane_path"), mark_of(clone),
                   clone.name()))
    check("the heir is keyed", clone.settings().get("pdf_pane_path") == P1)
    check("and carries the dead generation's mark", mark_of(clone) is not None
          and mark_of(clone)[1] != live().host.GENERATION, mark_of(clone))
    check("so it is stuck, with its line", is_stuck(clone, P1),
          (clone.name(), clone.get_status("pdfpane_err")))

elif ROUTE == "stuck-k0":
    # K0 at a stuck post (attack rest F3 (b)): a stuck Save As tab, clean
    # with a mark in its mirror; the old save's post reaches the new
    # generation, and the tab then reads dirty, so a close asks.
    add_mark(TAB1)
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    plant_stuck(TAB1, REFUSAL, REFUSAL)
    TAB1.dirty = False
    TAB1.run_command = lambda n, a=None: (
        setattr(TAB1, "dirty", True) if n == "pdf_pane_replace" else None)
    sublime_plugin.on_post_save(TAB1.id())        # the old save's post
    sublime.drain()
    check("the stuck tab with an unwritten mark reads dirty",
          TAB1.is_dirty())

elif ROUTE == "stuck-restart":
    # A restart is a new plugin host: every mark is another process's, so
    # no tab is stuck (S-2, S-7). The tabs planted before the first load
    # are each rebuilt, retargeted to their PDF (F-15), their caption given
    # back (S-6), the mark in the mirror back. Then the same-process arm
    # (assertion 4): a mark of THIS process and a dead generation stays
    # stuck through a reload.
    settle(lambda: all(loaded_tab(t) for t in (TAB1, TAB2, TAB3)))
    for tab in (TAB1, TAB2, TAB3):
        pdf = tab.settings().get("pdf_pane_path")
        check("a restart: %s rebuilt, named at its PDF, no stuck caption, "
              "no mark" % os.path.basename(pdf), loaded_tab(tab)
              and tab.file_name() == pdf and not tab.name().endswith(
                  "(restart Sublime)") and mark_of(tab) is None,
              (tab.file_name(), tab.name(), mark_of(tab)))
    check("its mark back: REFUSAL's tab holds its unwritten mark",
          len(live().viewer.VIEWERS[TAB2.id()].pending) == 1,
          live().viewer.VIEWERS[TAB2.id()].pending)
    check("the split view of r.pdf has no mark either",
          mark_of(RESTART_CLONE) is None, mark_of(RESTART_CLONE))
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    plant_stuck(TAB1, REFUSAL, REFUSAL)
    reload_boot()
    check("same process: still stuck after a reload",
          is_stuck(TAB1, P1), (TAB1.name(), TAB1.get_status("pdfpane_err")))

elif ROUTE == "stuck-nocore-start":
    # A held stuck tab, an exit, and a start with core broken (planted
    # before the first load): its mark is the last process's, so it is no
    # mark, and the no-core load detaches the tab like any other (S-2).
    check("no core", live() is None)
    check("the held tab of the last process is detached",
          detached(TAB1, P1), (TAB1.file_name(), TAB1.name()))
    check("and its mark is gone", mark_of(TAB1) is None, mark_of(TAB1))
    g_check("no core, the last process's held tab")


# ============================================== step 3: the per-tab carry

elif ROUTE in ("entry-save", "entry-save-noanchor"):
    # Sublime's reload of boot.py with its bytes unchanged (R-boot, vouched):
    # every tab's state crosses -- undo, redo and saved marks, its pending
    # one, its place, e.pdf's password with no prompt, the renderer found
    # (no discovery) -- and nothing is read: the layout is there at once,
    # the place applied before the first paint (B22).
    if ROUTE == "entry-save-noanchor":      # the control: the place not kept
        real_carry = live().pdfpane.carry_out

        def carry_without_place(*a, **k):
            out = real_carry(*a, **k)
            for t in TABS:
                t.settings().erase("pdf_pane_anchor")
            return out
        live().pdfpane.carry_out = carry_without_place
    TABE = opened(encrypted("e.pdf"), PASSWORD)
    WIN.front = TABE            # pwfocus: only the tab in front is asked
    before = with_undo(TAB1)
    honest(TAB1)
    revealed(TAB1)
    TAB1.y = 3000.0
    stored_by_a_tick(TAB1)
    y = TAB1.y
    reload_boot()
    V1 = live().viewer
    check("the renderer was carried: no discovery", V1._backend is not None
          and V1._discovery_started)
    check("the layouts are there at once: nothing read", loaded_tab(TAB1)
          and loaded_tab(TABE))
    check("its undo, saved marks and pending mark crossed",
          undo_state(TAB1) == before, (undo_state(TAB1), before))
    check("its place within a pixel", abs(TAB1.y - y) <= 1.0, (TAB1.y, y))
    check("e.pdf's password crossed: no prompt", WIN.panel is None
          and V1.VIEWERS[TABE.id()].password == PASSWORD,
          WIN.panel and WIN.panel["caption"])
    check("v.pdf's tab still dirty", TAB1.is_dirty())

elif ROUTE == "offon-carried":
    # An off/on (R-off): the undo and the place cross; the password does
    # not -- never held while PdfPane is off -- so e.pdf asks again, and
    # the renderer is found again.
    TABE = opened(encrypted("e.pdf"), PASSWORD)
    WIN.front = TABE            # pwfocus: only the tab in front is asked
    before = with_undo(TAB1)
    honest(TAB1)
    revealed(TAB1)
    TAB1.y = 3000.0
    stored_by_a_tick(TAB1)
    y = TAB1.y
    off()
    check("while off, no password is held",
          handoff() is not None and all(
              "password" not in carry
              for carry in handoff()["views"].values()), handoff())
    reload_boot()
    check("the renderer is found again", live().viewer._backend is None)
    settle(lambda: loaded_tab(TAB1))
    check("its undo, saved marks and pending mark crossed",
          undo_state(TAB1) == before, (undo_state(TAB1), before))
    check("its place within a pixel", abs(TAB1.y - y) <= 1.0, (TAB1.y, y))
    check("e.pdf asks for its password again", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10), WIN.panel and WIN.panel["caption"])

elif ROUTE == "password-never-off":
    # A hand-over left waiting by a vouched reload whose load had no core
    # keeps the password; the off that follows strips it from that waiting
    # hand-over too (his S-7: never held while PdfPane is off).
    TABE = opened(encrypted("e.pdf"), PASSWORD)
    WIN.front = TABE            # pwfocus: only the tab in front is asked
    plant("core/layout.py", *BROKEN)
    reload_boot()                           # vouched, and no core
    check("no core: the hand-over waits, and holds no password (F9: to him "
          "PdfPane is off)", live() is None and handoff() is not None
          and "password" not in handoff()["views"][TABE.id()],
          handoff() and handoff()["views"][TABE.id()].keys())
    off()
    check("the off strips it from the waiting hand-over",
          "password" not in handoff()["views"][TABE.id()],
          handoff()["views"][TABE.id()].keys())
    plant("core/layout.py", BROKEN[1], BROKEN[0])
    reload_boot()
    check("on: e.pdf asks for its password", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10), WIN.panel and WIN.panel["caption"])
    WIN.enter(PASSWORD)
    settle(lambda: loaded_tab(TABE), 10)
    # A failed start after a vouched reload (F9): its tabs shown as off, so
    # the carry it took holds no password either.
    START_PLANT = ("    V.judge_all()\n",
                   "    V.judge_all()\n"
                   "    raise RuntimeError('planted: the start raises')\n")
    plant("core/pdfpane.py", *START_PLANT)
    reload_boot()                           # vouched, and the start raises
    check("a failed start: its carry holds no password",
          live() is not None and TABE.id() in live().viewer._carried
          and "password" not in live().viewer._carried[TABE.id()],
          live() and live().viewer._carried.get(TABE.id(), {}).keys())

elif ROUTE == "made-saved":
    # One field that cannot be carried is left out with its line; the
    # others still cross (M2' C: one raise lost the password, the undo and
    # the place). Here e.pdf's saved marks hold something that is not one.
    TABE = opened(encrypted("e.pdf"), PASSWORD)
    WIN.front = TABE            # pwfocus: only the tab in front is asked
    before = with_undo(TAB1)
    # e.pdf's history holds something that is not plain data (planted on
    # its dump: the one field the carry cannot take).
    live().viewer.VIEWERS[TABE.id()].history.dump = \
        lambda *a, **k: {"planted": object()}
    said = console(reload_boot)
    check("its line names the field and the file",
          "could not carry history of" in said and "e.pdf" in said)
    check("e.pdf's password crossed all the same: no prompt",
          WIN.panel is None
          and live().viewer.VIEWERS[TABE.id()].password == PASSWORD)
    check("v.pdf's history crossed: its saved mark by its number",
          undo_state(TAB1) == before, (undo_state(TAB1), before))

elif ROUTE == "kept-not-retried":
    # A kept tab whose PDF is not there, and a kept locked one (a mark in
    # its mirror, so Cancel keeps it): a vouched reload retries neither,
    # asks nothing, and says no "not there right now" again (C-9).
    TABG = View(WIN, os.path.join(FILES, "gone.pdf"))
    E = encrypted("e.pdf")
    TABE = View(WIN, E)
    TABE.settings().set("pdf_pane_pending", [dict(MIRROR_ITEM)])
    TABE.dirty = True
    said = console(lambda: (live().viewer.rebuild_views(), settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10)))
    check("kept: gone.pdf not there right now", "not there right now" in said)
    WIN.escape()                            # kept, for its mark
    check("e.pdf kept after Cancel", TABE.valid)
    said = console(lambda: (reload_boot(), settle(loaded)))
    check("after a vouched reload: gone.pdf not retried",
          "not there right now" not in said)
    check("and e.pdf not asked again", WIN.panel is None
          and "password to e.pdf" not in said,
          WIN.panel and WIN.panel["caption"])

elif ROUTE == "13b":
    # HANDOFF_FORMAT bumped in the new code (via R-boot): the hand-over is
    # from another version, dropped with its line -- the password asked, as
    # at a restart; and the undo as at a restart too: the better undo keeps
    # the history in the tab's own key (pdf_pane_history, 9.1/9.4), which
    # the new generation reads as a restart does, not the dropped carry.
    TABE = opened(encrypted("e.pdf"), PASSWORD)
    WIN.front = TABE            # pwfocus: only the tab in front is asked
    before = with_undo(TAB1)
    # The number the tree has now, plus one: read from viewer.py, never
    # pinned here, so a later bump needs no edit of this route.
    with open(os.path.join(TREE, "core", "viewer.py"),
              encoding="utf-8") as f:
        number = int(re.search(r"^HANDOFF_FORMAT = (\d+)$", f.read(),
                               re.M).group(1))
    plant("core/viewer.py", "HANDOFF_FORMAT = %d\n" % number,
          "HANDOFF_FORMAT = %d\n" % (number + 1))
    said = console(lambda: (reload_boot(), settle(loaded)))
    check("the line: from another version", "from another version" in said)
    check("the undo as at a restart: the tab's own history key",
          undo_state(TAB1) == before, (undo_state(TAB1), before))
    check("e.pdf asks for its password", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10), WIN.panel and WIN.panel["caption"])

elif ROUTE == "search-carried":
    # An active search crosses a vouched reload as its query and flags
    # (C-7): nothing scrolls, no hit is shown again; the prompt prefills
    # them; and a find-next starts the search again from the page he is
    # on.
    V0 = live().viewer
    flags = live().pdftext.Flags(case=True)
    viewer = V0.VIEWERS[TAB2.id()]
    viewer.start_search("the", flags)
    honest(TAB2)
    TAB2.y = 2000.0
    y = TAB2.y
    # A tab he scrolled has been read by a tick: laid, its place stored --
    # the place a reload keeps (the restart spot's handoff_pair writes none
    # for a view never laid with no stored place: a fresh open's wait).

    def read_by_a_tick():
        viewer.last_stat = 0.0
        viewer.poll()
        return viewer.tab_place.laid \
            and viewer.tab_place.last_position == (0.0, y)
    check("the tab is read by a tick: laid, its place stored",
          settle(read_by_a_tick, 10),
          (viewer.tab_place.laid, viewer.tab_place.last_position))
    reload_boot()
    settle(lambda: loaded_tab(TAB2))
    new = live().viewer.VIEWERS[TAB2.id()]
    check("its query and flags crossed, as the new code's Flags",
          new.last_query == "the" and tuple(new.last_flags) == tuple(flags)
          and type(new.last_flags) is live().pdftext.Flags,
          (new.last_query, new.last_flags))
    check("nothing scrolled, no hit shown", abs(TAB2.y - y) <= 1.0
          and new.search is None and not new.text_rects, (TAB2.y, y))
    bar = live().findui.bar_for(WIN, create=True)
    bar.open(TAB2, new)
    check("the prompt prefills it", WIN.panel is not None
          and WIN.panel["text"] == "the", WIN.panel and WIN.panel["text"])
    WIN.escape()
    bar.walk(TAB2, new)
    check("find-next starts it again from the page he is on",
          new.search is not None and new.search.query == "the"
          and new.search.start_page == new.tab_place.current_page(),
          new.search and (new.search.start_page, new.tab_place.current_page()))

elif ROUTE == "flags-plain":
    # C-11': pdftext.Flags is a namedtuple -- a tuple of a generation's own
    # class -- and is not plain; the flags cross as a list and come back
    # as the new generation's class.
    V0 = live().viewer
    try:
        V0._require_plain(live().pdftext.PLAIN, "flags")
        refused = False
    except TypeError:
        refused = True
    check("_require_plain refuses pdftext.PLAIN", refused)
    old_flags = live().pdftext.Flags
    V0.VIEWERS[TAB2.id()].start_search("the", old_flags(regex=False,
                                                        case=True))
    reload_boot()
    settle(lambda: loaded_tab(TAB2))
    new = live().viewer.VIEWERS[TAB2.id()].last_flags
    check("the carried flags are the new generation's Flags",
          type(new) is live().pdftext.Flags and type(new) is not old_flags
          and tuple(new) == (False, True, False), (type(new), new))

elif ROUTE == "marks-identity":
    # The marks' one plain form (C-13) across a vouched reload: a saved
    # mark undone (its removal queued), a pending addition undone, and an
    # undone edit of a mark that no longer fits (a stale op: its entry's
    # `fits` False, planted as a read that found it changed); then ctrl+y
    # and a save: one mark per redo, no duplicate; the stale op stays
    # refused; the saved mark's removal removes its object (the better
    # undo's history).
    def marks_in(path):
        """The marks in the file, as the renderer reads them."""
        return sorted((a.kind, a.contents) for page in
                      live().viewer._backend.annotations(path).values()
                      for a in page) if isinstance(
            live().viewer._backend.annotations(path), dict) else sorted(
            (a.kind, a.contents) for a in
            live().viewer._backend.annotations(path))
    add_mark(TAB1)
    save(TAB1, clean_at_post=True)
    marks_before = marks_in(P1)
    viewer = live().viewer.VIEWERS[TAB1.id()]
    # The fake's save rebuilds the buffer, which reads the marks again: a
    # step that writes to a saved mark waits for that read (5.1, "still
    # being read").
    settle(lambda: viewer.marks_verified, 10)
    said = viewer.undo_mark()               # the saved one: its removal
    check("ctrl+z on the saved mark queues its removal",
          [m.op for m in viewer.pending] == ["remove"], said)
    viewer.note_at(1, 80.0, 80.0, "a pending addition")
    sticky = [a for page in viewer.annots_by_page.values() for a in page
              if a.contents.startswith("This is a /Text")]
    check("the file's own sticky note is there to edit", len(sticky) == 1,
          sticky)
    viewer.note_annotation(sticky[0], "sticky, edited")
    viewer.undo_mark()                      # undone: the sticky's edit
    viewer.undo_mark()                      # undone: the addition
    # The stale op: the sticky note's entry does not fit (no separate
    # stale list in the history model: `fits`, which undo_state compares).
    stale = next(e for e in viewer.history.table.values()
                 if e.obj == sticky[0].obj)
    stale.fits = False
    before = undo_state(TAB1)
    removal = [(m.op, m.annot.obj) for m in viewer.pending]
    reload_boot()                        # asked before any read lands
    new = live().viewer.VIEWERS[TAB1.id()]
    check("the history crossed: the undone addition by its serial, each "
          "mark's state and fit", undo_state(TAB1) == before,
          (undo_state(TAB1), before))
    check("the saved mark's removal crossed, by its number",
          [(m.op, m.annot.obj) for m in new.pending] == removal,
          [(m.op, m.annot.obj) for m in new.pending])
    redone = new.redo_mark()
    serials = [m.annot.serial for m in new.pending if m.op == "add"]
    check("ctrl+y puts the addition back, once", redone is not None
          and len(serials) == 1 and serials.count(serials[0]) == 1,
          (redone, serials))
    # A write to a saved mark waits for the reload's read (5.1); the read
    # leaves a settled entry it finds unchanged as it was -- unfit.
    settle(lambda: new.marks_verified, 10)
    at = new.history.at
    refused = new.redo_mark()
    check("ctrl+y on the stale op is refused, nothing moved",
          "no longer fits" in (refused or "") and "not redone" in refused
          and new.history.at == at, refused)
    settle(lambda: loaded_tab(TAB1))
    TAB1.dirty = True
    save(TAB1, clean_at_post=True)
    after = marks_in(P1)
    check("the save: the addition written once, the saved mark removed",
          after.count(("Text", "a pending addition")) == 1
          and len(after) == len(marks_before), (marks_before, after))

elif ROUTE == "reading-vouched":
    # C-14: a read-back in flight crosses a vouched reload: the new Viewer's
    # first write (the carried build's, at once) finds its page lines still
    # there -- the read has not landed -- so it is still in flight, and a
    # mark asked for now waits ("being read back"); after an off/on it is
    # dropped (reading-offon). This fake buffer holds what is written into
    # it, as Sublime's does, so the page lines are told from the read.
    holds_its_text(TAB1)
    live().viewer._reading[TAB1.buffer_id()] = (1, 2, 3, 4)
    reload_boot()
    check("vouched: the read-back is still in flight",
          live().viewer._reading.get(TAB1.buffer_id()) == (1, 2, 3, 4))
    del STATUS[:]
    live().viewer.VIEWERS[TAB1.id()].note_at(1, 50.0, 50.0, "now")
    check("so its marks wait", live().viewer.reading_back(TAB1))

elif ROUTE == "reading-offon":
    V0 = live().viewer
    V0._reading[TAB1.buffer_id()] = (1, 2, 3, 4)
    off()
    reload_boot()
    check("off/on: no read-back held for good",
          TAB1.buffer_id() not in live().viewer._reading)

elif ROUTE == "closed-carried":
    # C-15: a reload between a clone's on_close and the original's
    # on_pre_close (a window closing): CLOSED crosses, so the closed clone
    # is never named the heir.
    clone = View(WIN, None, buf=TAB1.buf)
    clone._file = TAB1.file_name()
    sublime_plugin.on_close(clone.id())     # 4213: still is_valid()
    off()
    reload_boot()
    settle(loaded)
    check("CLOSED crossed the off/on", clone.id() in live().viewer.CLOSED)
    sublime_plugin.on_pre_close(TAB1.id())
    TAB1.close()
    sublime_plugin.on_close(TAB1.id())
    sublime.drain()
    check("the closed clone was not named the heir",
          not clone.settings().get("pdf_pane_path"),
          clone.settings().get("pdf_pane_path"))

elif ROUTE == "renderer-changed":
    # C-5': renderer.py changed (a comment) before a vouched reload: the
    # carried boxes draw the first frame, and the change mark is set, so
    # poll reads the geometry again; the renderer is found again. A second
    # hand-over before that read keeps the mark (triage 029 (c): the boxes
    # are still the old renderer's); an off/on with renderer.py unchanged
    # after the read sets no mark.
    holds_its_text(TAB1)               # so poll goes past its repair
    plant("core/renderer.py", "import atexit\n", "import atexit  # edited\n")
    reload_boot()
    check("renderer.py changed: the renderer is found again",
          live().viewer._backend is None)
    settle(lambda: loaded_tab(TAB1))
    # The renderer arm (the declined-reload rule, v5 0.1): read again at
    # the next complete tick.
    check("and the carried boxes are read again (the renderer arm)",
          live().viewer.VIEWERS[TAB1.id()]._renderer_stale)
    # Revert: the carry's "renderer" back to RENDERER_STAMP whatever the
    # arm (the second hand-over stamped the old boxes current).
    off()
    reload_boot()
    settle(lambda: loaded_tab(TAB1))
    check("029(c): an off/on before the re-read: the renderer arm kept",
          live().viewer.VIEWERS[TAB1.id()]._renderer_stale)
    v = live().viewer.VIEWERS[TAB1.id()]
    v.last_stat = 0.0
    v.poll()
    sublime.drain()
    settle(lambda: v.disk[0] != live().viewer.declined.RELOADING
           and not v._renderer_stale, 20)
    check("the re-read at the next tick ends the arm",
          not v._renderer_stale, (v._renderer_stale, v.disk[0]))
    off()
    reload_boot()
    settle(lambda: loaded_tab(TAB1))
    check("an off/on after it, renderer.py unchanged: no renderer arm",
          not live().viewer.VIEWERS[TAB1.id()]._renderer_stale)

elif ROUTE == "renderer-fails":
    # M-10 (attack-min-messages): the renderer arm over a carried tab whose
    # re-read fails, its file unchanged. The failure is the claimed file's
    # (the claim and the state stay): it is tried once, then again only at
    # Reload or a file change -- never at every disk tick. Control first: a
    # re-read that succeeds ends the arm after one read. The geometry read
    # is counted (and refused, while FAILING) on the live generation's
    # backend class: a tool that fails this document every time.
    TICKS = 8
    READS = []
    FAILING = [False]
    holds_its_text(TAB1)               # so poll goes past its repair

    def instrument():
        """Count every geometry read of the live generation (one per
        reload), refused while FAILING as a tool's run fails."""
        v = live().viewer.VIEWERS[TAB1.id()]
        cls = type(v.backend)
        name = ("geometry_outline" if getattr(cls, "geometry_outline", None)
                is not None else "geometry")
        real = getattr(cls, name)

        def read(self, *a, **k):
            READS.append(name)
            if FAILING[0]:
                raise live().viewer.R.RendererError(
                    "mutool: cannot open document (exit 1)")
            return real(self, *a, **k)
        setattr(cls, name, read)
        return v

    def ticks(v, n=TICKS):
        """`n` of poll's disk ticks (every 0.7 s), each waiting for the
        reload it started to answer: what n * 0.7 s do to the tab."""
        printed = console(lambda: [
            (setattr(v, "last_stat", 0.0), v.poll(), sublime.drain(),
             settle(lambda: v.disk[0] != live().viewer.declined.RELOADING,
                    20)) for _ in range(n)])
        return printed.count("PdfPane: reload of ")

    def carried(edit):
        plant("core/renderer.py", *edit)
        reload_boot()
        settle(lambda: loaded_tab(TAB1))
        return instrument()

    # The control: the re-read succeeds.
    v = carried(("import atexit\n", "import atexit  # edited 1\n"))
    check("control: the carried tab's renderer arm is armed",
          v._renderer_stale)
    failed = ticks(v)
    check("control: %d ticks, one read, the arm ended" % TICKS,
          len(READS) == 1 and not v._renderer_stale and failed == 0
          and v.disk[0] == live().viewer.declined.CLAIMED,
          (len(READS), v._renderer_stale, failed, v.disk[0]))

    # The loop: the same file, its re-read refused every time.
    del READS[:]
    v = carried(("# edited 1\n", "# edited 2\n"))
    FAILING[0] = True
    check("loop: the carried tab's renderer arm is armed", v._renderer_stale)
    claim = v.claim
    failed = ticks(v)
    say("  reads and 'reload of ... failed' lines over %d ticks" % TICKS,
        (len(READS), failed))
    check("loop: %d ticks over the unchanged file, ONE failed read" % TICKS,
          len(READS) == 1 and failed == 1, (len(READS), failed))
    err = TAB1.get_status("pdfpane_err")
    check("loop: the line says the failure truly, the claim kept",
          err.startswith("PdfPane: could not read v.pdf again (mutool")
          and v.claim == claim
          and v.disk[0] == live().viewer.declined.CLAIMED, (err, v.disk[0]))

    # Reload still tries again: once, then the ticks leave it.
    del READS[:]
    console(lambda: (v.reload(), settle(
        lambda: v.disk[0] != live().viewer.declined.RELOADING, 20)))
    failed = ticks(v)
    check("Reload: tried again once, then no tick reads",
          len(READS) == 1 and failed == 0, (len(READS), failed))

    # A file change still tries again: once (changed, failed_at), and the
    # line says it changed.
    del READS[:]
    another_program_writes(P1, os.path.join(FIX, "outline.pdf"))
    failed = ticks(v)
    disk = TAB1.get_status("pdfpane_disk")
    check("a file change: tried again once, then no tick reads",
          len(READS) == 1 and failed == 1
          and v.disk[0] == live().viewer.declined.CHANGED
          and "changed on disk and could not be read" in disk,
          (len(READS), failed, v.disk[0], disk))

    # And the tool works again: Reload reads it, the line goes.
    FAILING[0] = False
    del READS[:]
    console(lambda: (v.reload(), settle(
        lambda: v.disk[0] != live().viewer.declined.RELOADING, 20)))
    ticks(v)
    check("the tool back: Reload reads it, the tab claims it, no line",
          len(READS) == 1 and v.disk[0] == live().viewer.declined.CLAIMED
          and v.claim == live().viewer.file_state(P1)
          and not TAB1.get_status("pdfpane_err"),
          (len(READS), v.disk[0], TAB1.get_status("pdfpane_err")))

elif ROUTE == "midwrite":
    # A vouched reload while a build is writing v.pdf (half of it there):
    # the carried build reads nothing, so the tab keeps its pages and is
    # never closed; once the file is complete, poll reads it again.
    holds_its_text(TAB1)
    full = open(P1, "rb").read()
    with open(P1, "wb") as f:
        f.write(full[:len(full) // 2])
    reload_boot()
    # The carried claim is the complete file's; the half-written one is
    # not it, and poll's tick decides it (the declined-reload rule, v5
    # 0.1): nothing is read while it has no %%EOF.
    check("mid-write: the tab kept, laid out, nothing read", TAB1.valid
          and loaded_tab(TAB1)
          and live().viewer.VIEWERS[TAB1.id()].claim
          != live().viewer.file_state(P1))
    with open(P1, "wb") as f:
        f.write(full)                       # the build ends
    viewer = live().viewer.VIEWERS[TAB1.id()]
    pages = viewer.n_pages()
    reloads = []
    real_reload = viewer.reload
    viewer.reload = lambda: (reloads.append(1), real_reload())
    for _ in range(40):
        sublime.drain_delayed(20)
        sublime.drain()
        time.sleep(0.05)
    say("  poll's reloads, claim", (len(reloads), viewer.claim,
                                   live().viewer._ticking))
    check("complete: read again, still open", TAB1.valid and loaded_tab(TAB1)
          and live().viewer.VIEWERS[TAB1.id()].claim
          == live().viewer.file_state(P1)
          and live().viewer.VIEWERS[TAB1.id()].n_pages() == pages)

elif ROUTE == "stale-geom":
    # The carry's stamp is the geometry read's, never the claimed mtime: a
    # PDF rewritten with another page count, its change claimed (poll's
    # stat) but not read yet, then a vouched reload: poll reads it again,
    # and the tab shows the new page count.
    holds_its_text(TAB1)
    viewer = live().viewer.VIEWERS[TAB1.id()]
    old_pages = viewer.n_pages()
    another_program_writes(P1, os.path.join(FIX, "photograph.pdf"))
    later = os.stat(P1).st_mtime_ns + 3 * 10 ** 9
    os.utime(P1, ns=(later, later))
    viewer.stat()                           # the claim, before the read
    reload_boot()
    for _ in range(40):
        sublime.drain_delayed(20)
        sublime.drain()
        time.sleep(0.05)
    new_pages = live().viewer.VIEWERS[TAB1.id()].n_pages()
    check("the new page count, read again", new_pages != old_pages,
          (old_pages, new_pages))

elif ROUTE == "dirty-through":
    # A marked tab stays dirty through a vouched reload, at every step:
    # never scratch while its marks are unwritten (the dot never reads
    # clean, RS-dot).
    add_mark(TAB1)
    scratch = []
    real_scratch = TAB1.set_scratch
    TAB1.set_scratch = lambda v: (scratch.append(v), real_scratch(v))
    reload_boot()
    settle(lambda: loaded_tab(TAB1))
    check("never made scratch", True not in scratch, scratch)
    check("still dirty, its mark pending", TAB1.is_dirty()
          and len(live().viewer.VIEWERS[TAB1.id()].pending) == 1)

elif ROUTE == "fallback-carried":
    # The find fallback lasts until the tab is reopened, not until the code
    # is: it crosses a vouched reload (C-2'), and an off/on starts it anew.
    live().findui._FALLBACK[TAB1.id()] = "a signal"
    reload_boot()
    check("vouched: the fallback crossed",
          live().findui._FALLBACK.get(TAB1.id()) == "a signal")
    off()
    reload_boot()
    check("off/on: it starts anew", TAB1.id() not in live().findui._FALLBACK)

elif ROUTE == "backend-carried":
    # C-3': the renderer found crosses a vouched reload (no discovery); an
    # off/on finds it again.
    reload_boot()
    check("vouched: the renderer crossed", live().viewer._backend is not None)
    off()
    reload_boot()
    check("off/on: found again", live().viewer._backend is None)

elif ROUTE == "start-raises-carried":
    # A start that raises (after taking the hand-over): the next good load
    # still gets the tabs' carry -- a generation hands on what it was handed
    # and never used.
    before = with_undo(TAB2)
    START_PLANT = ("    V.judge_all()\n",
                   "    V.judge_all()\n"
                   "    raise RuntimeError('planted: the start raises')\n")
    plant("core/pdfpane.py", *START_PLANT)
    edit_boot("an edit")
    reload_boot()
    plant("core/pdfpane.py", *START_PLANT[::-1])
    edit_boot("fixed")
    reload_boot()
    settle(loaded)
    check("the undo crossed the failed start", undo_state(TAB2) == before,
          (undo_state(TAB2), before))


# ============================================== step 3's review: F3, F4

elif ROUTE == "saving-rebuild-stuck-clone":
    # Assertion (2)'s stuck-clone arm (review F3, the reviewer's row): a
    # stuck buffer split -- a keyed clone with no Viewer -- its stuck save
    # open, rebuild_views running inside it (the clone recorded as skipped
    # for saving), then the post: nothing of the buffer is attached.
    clone = View(WIN, P1, buf=TAB1.buf)
    settle(lambda: loaded_tab(TAB1))
    add_mark(TAB1)
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    plant_stuck(TAB1, REFUSAL, REFUSAL)
    live().viewer.VIEWERS.pop(clone.id(), None)
    TAB1.dirty = True
    state = {}

    def inside():
        live().viewer.rebuild_views()
        gap = live().viewer.SAVES.get(TAB1.buffer_id())
        state["kind"] = gap and gap.kind
        state["skipped"] = list(gap.skipped) if gap else None
    TAB1.retarget(P1 + ".target")       # an API save: REFUSAL is RC-S's
    save(TAB1, inside)
    sublime.drain()
    check("the stuck record recorded the clone as skipped",
          state["kind"] == "stuck" and clone.id() in (state["skipped"] or ()),
          state)
    check("after the stuck post, no Viewer on either view",
          TAB1.id() not in live().viewer.VIEWERS
          and clone.id() not in live().viewer.VIEWERS,
          list(live().viewer.VIEWERS))

elif ROUTE == "stuck-held-nameless":
    # Review F4: a held save whose tab has no name at the reload (the name
    # gone mid-save): its resting name is REFUSAL, never None, so the mark
    # is still a mark and the tab still stuck.
    fake_holds()
    add_mark(TAB1)
    held_on(TAB1)
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL

    def inside():
        TAB1._file = None                   # the name gone inside the save
        sublime_plugin.reload_plugin(PKG + ".boot")
    save(TAB1, inside)
    settle(lambda: loaded_tab(TAB2))
    sublime.drain()
    check("its mark rests at REFUSAL", mark_of(TAB1) is not None
          and mark_of(TAB1)[2:] == [REFUSAL], mark_of(TAB1))
    check("and the tab is stuck", is_stuck(TAB1, P1),
          (TAB1.name(), mark_of(TAB1)))


elif ROUTE == "rv-kept-carried":
    # Review F1 (the reviewer's row): a tab whose Viewer crossed one vouched
    # reload as a carry, its PDF gone meanwhile: the first rebuild keeps it
    # ("not there right now"), its carry untaken. A second vouched reload
    # does not retry it: it is a kept tab, whatever its carry (C-9).
    settle(lambda: loaded_tab(TAB1))
    os.rename(P1, P1 + ".away")
    said1 = console(lambda: (reload_boot(), settle(lambda: False, 3)))
    check("first vouched reload: v.pdf not there right now",
          "not there right now" in said1)
    check("its carry was never taken", TAB1.id() in live().viewer._carried)
    said2 = console(lambda: (reload_boot(), settle(lambda: False, 3)))
    check("second vouched reload: v.pdf not retried, no line again",
          "not there right now" not in said2, said2[-300:])
    os.rename(P1 + ".away", P1)

elif ROUTE == "rv-stuck-twice":
    # Review F2 (the reviewer's row): a held stuck tab, its stuck save's pre
    # in generation B, and a vouched reload inside THAT save: the mark stays
    # the earlier generation's, resting at v.pdf, and the post with no
    # record puts the tab back there; C's own refused save rests it there.
    fake_holds()
    add_mark(TAB1)
    held_on(TAB1)
    save(TAB1, inside=lambda: (sublime_plugin.reload_plugin(PKG + ".boot"),
                               fake_holds()))
    settle(lambda: loaded_tab(TAB2))
    sublime.drain()
    check("stuck at v.pdf", TAB1.file_name() == P1 and is_stuck(TAB1, P1),
          (TAB1.file_name(), mark_of(TAB1)))
    TAB1.dirty = True
    save(TAB1, inside=lambda: (sublime_plugin.reload_plugin(PKG + ".boot"),
                               fake_holds()))
    sublime.drain()
    check("the reload inside its own refused save: the mark still rests at "
          "v.pdf, and its post put it back there", mark_of(TAB1)[2:] == [P1]
          and TAB1.file_name() == P1, (TAB1.file_name(), mark_of(TAB1)))
    TAB1.dirty = True
    save(TAB1)
    check("C's own refused save rests it at v.pdf (A''''s held price)",
          TAB1.file_name() == P1 and is_stuck(TAB1, P1), TAB1.file_name())

elif ROUTE == "boot-edited":
    # Sublime's reload of a boot.py whose BYTES changed (R-boot', his own
    # edit): not vouched -- the tabs detached on the way and given back,
    # the undo and place carried, the password asked again.
    TABE = opened(encrypted("e.pdf"), PASSWORD)
    WIN.front = TABE            # pwfocus: only the tab in front is asked
    before = with_undo(TAB1)
    # An honest buffer, one line per page: the fake's never is, so any poll tick
    # would repair it and put the viewport at the top, a race with this row's
    # read of the place (review of C1, F1).
    pages = live().viewer.VIEWERS[TAB1.id()].n_pages()
    TAB1.text = "\n" * (pages - 1)
    revealed(TAB1)
    TAB1.y = 3000.0
    stored_by_a_tick(TAB1)
    n0 = len(TAB1.retargets)
    edit_boot("his edit")
    reload_boot()
    check("detached on the way", "" in TAB1.retargets[n0:], TAB1.retargets)
    settle(lambda: loaded_tab(TAB1))
    check("given back, carried", given_back(TAB1, P1)
          and undo_state(TAB1) == before and abs(TAB1.y - 3000.0) <= 1.0,
          (TAB1.file_name(), undo_state(TAB1), TAB1.y))
    check("the password asked again", settle(
        lambda: WIN.panel is not None and "e.pdf" in WIN.panel["caption"],
        10))

elif ROUTE == "vouch-then-off":
    # B16: the vouch is computed at each unload, never stored. A vouched
    # boot.py save (R-boot, its bytes unchanged) keeps every tab on its
    # PDF; a disable after it is not vouched, and detaches every tab.
    marks0 = [len(t.retargets) for t in TABS]
    reload_boot()
    settle(lambda: loaded_tab(TAB1))
    check("the vouched boot.py save: no tab taken off its PDF", all(
        "" not in t.retargets[n:] for t, n in zip(TABS, marks0)),
        [t.retargets for t in TABS])
    off()
    check("then a disable: every tab detached", detached(TAB1, P1)
          and detached(TAB2, P2), [(t.file_name(), t.name()) for t in TABS])

elif ROUTE == "rv-b40-valid-write":
    # REVIEWER: a write of a valid PDF over v.pdf outside any save of his
    # (here another document's bytes): "nothing written to the PDF outside
    # his save" is broken; does B40's after-row check see it?
    before = sha(P1)
    shutil.copy(os.path.join(FIX, "outline.pdf"), P1)
    say("  v.pdf before / after", (before, sha(P1)))

elif ROUTE == "x-stuck-off-syntax":
    # S-3' under K-CAP: at an off, a stuck tab and a tab whose save is open
    # get Plain Text only -- no syntax box asks for the page syntax while
    # PdfPane is off -- with no caption, no caption mark and no retarget, so
    # they keep their names in both modes; Save All writes nothing over
    # either PDF.
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    plant_stuck(TAB2, REFUSAL, None)
    add_mark(TAB1)
    state = {}

    def inside():
        moves = {tab.id(): len(tab.retargets) for tab in TABS}
        names = {tab.id(): tab.name() for tab in TABS}
        since = len(SET_NAMES)
        off()
        state["tabs"] = [(tab.name() == names[tab.id()], tab.syntax,
                          tab.settings().get("pdf_pane_caption"),
                          tab.file_name(), len(tab.retargets) - moves[tab.id()],
                          captions_on_named(tab, since)) for tab in TABS]
    save(TAB1, inside)
    for tab, (same, syntax, mark, file_name, moved, captions) in zip(
            TABS, state["tabs"]):
        label = "gap" if tab is TAB1 else "stuck"
        check("%s tab at the off: Plain Text, its caption untouched, no "
              "caption mark, no retarget, still named" % label, same
              and syntax == PLAIN_TEXT and not mark and moved == 0
              and file_name is not None and not captions,
              (same, syntax, mark, moved, file_name, captions))
    check("no syntax box: no tab of PdfPane's on another syntax while off",
          all(tab.syntax == PLAIN_TEXT for tab in TABS),
          [tab.syntax for tab in TABS])
    before = {path: sha(path) for path in (P1, P2)}
    for tab in TABS:
        tab.dirty = True
    save_all()
    check("Save All while off writes nothing over either PDF", all(
        sha(path) == was for path, was in before.items()),
        [sha(path) for path in before])

elif ROUTE == "x-stuck-caption-name":
    # Sitting 1, item 3 (S-6'): at a load, a stuck tab gets its stuck
    # caption first, then one retarget to its resting place if the caption
    # cleared the name -- held, decoy and REFUSAL alike, in both modes; its
    # first File > Save then reaches S-5 (no Save As dialog).
    fake_holds()
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    decoy = os.path.join(tempfile.gettempdir(), "pdfpane-save-planted.txt")
    with open(decoy, "w") as f:
        f.write("\n" * 7)
    P3 = os.path.join(FILES, "r.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TAB3 = View(WIN, P3)
    HELD[8001] = P1                     # the dead generation's hold
    kinds = [("held", TAB1, P1), ("decoy", TAB2, decoy),
             ("REFUSAL", TAB3, REFUSAL)]
    for kind, tab, at in kinds:
        plant_stuck(tab, at, at)
    since = len(SET_NAMES)
    reload_boot()
    settle(lambda: all(is_stuck(tab, tab.settings().get("pdf_pane_path"))
                       for _kind, tab, _at in kinds), 10)
    check("K-CAP: no caption set on a stuck tab at the load", not any(
        captions_on_named(tab, since) or tab.name()
        for _kind, tab, _at in kinds),
        [(tab.name(), captions_on_named(tab, since)) for _k, tab, _a in kinds])
    for kind, tab, at in kinds:
        check("%s: stuck at the load, named at its resting place" % kind,
              is_stuck(tab, tab.settings().get("pdf_pane_path"))
              and tab.file_name() == at, (tab.name(), tab.file_name()))
    taken = count_stuck_saves()
    for kind, tab, at in kinds[:2]:
        del taken[:]
        tab.dirty = True
        save(tab)
        check("%s: the first File > Save reaches S-5 and rests at %s" % (
            kind, os.path.basename(at)), taken == [tab.id()]
            and tab.file_name() == at, (taken, tab.file_name()))

elif ROUTE == "rv-b40-write-then-save":
    # REVIEWER: a valid PDF written over v.pdf outside his save, then a
    # later save of v.pdf's tab: B40 must still see the first write.
    shutil.copy(os.path.join(FIX, "outline.pdf"), P1)
    TAB1.dirty = True
    save(TAB1)
    say("  v.pdf after", sha(P1))

elif ROUTE == "rv-b40-write-inside-save":
    # REVIEWER: a valid PDF written over v.pdf inside the gap of a save of
    # its tab (as a late belt or another generation's write would be).
    add_mark(TAB1)
    TAB1.dirty = True
    save(TAB1, inside=lambda: shutil.copy(os.path.join(FIX, "outline.pdf"), P1))
    say("  v.pdf after", sha(P1))

elif ROUTE == "fo7-detach-erase":
    # The fold's BS-5, row fo7: an unvouched unload detaches BEFORE the
    # core's plugin_unloaded, so the pages are still up when Plain Text
    # changes the font under them (a full re-layout per big document).
    # (a) In each Plain Text branch -- a save open, a buffer that could not
    # be taken off its PDF, the normal end -- erase_phantoms("pdfpane") is
    # recorded before any assign_syntax(PLAIN_TEXT) of that buffer, and no
    # page of the core's set is drawn when Plain Text lands. (b) The core's
    # close after it raises nothing and leaves no phantom, through Sublime's
    # path for an id already erased: ignored (the review's C3-3). Reverts:
    # the erase dropped from _to_plain_text, one branch assigning Plain Text
    # directly, boot's key or the core's changed.
    #
    # The model, as Sublime draws: phantoms belong to the buffer; an erase
    # by key takes every phantom of that key off the buffer, whichever view
    # asks, and leaves the Viewer's PhantomSet holding ids that are gone; a
    # PhantomSet's update erases each old phantom by its id, and an id no
    # longer on the buffer is ignored.
    import itertools
    import traceback as tb
    LOG = []
    printed = []
    GONE = {}                           # buffer id -> phantom ids erased
    IGNORED = []                        # ids erased again: ignored
    PIDS = itertools.count(1)
    real_print_exc = tb.print_exc

    def counted(*a, **k):
        printed.append(1)
        real_print_exc(*a, **k)
    tb.print_exc = counted

    def pid(phantom):
        if not hasattr(phantom, "_pid"):
            phantom._pid = next(PIDS)
        return phantom._pid

    # The generation being unloaded, taken at each branch's start: on the
    # 314 order boot's module is popped from sys.modules before its hook
    # runs, so live() finds no core while the detach runs.
    CORE = [None]

    def sets_on(buf):
        core = CORE[0]
        return [] if core is None else [
            viewer.ps for viewer in list(core.viewer.VIEWERS.values())
            if viewer.view.buf is buf]

    def drawn(buf):
        gone = GONE.get(buf.bid, set())
        return sum(1 for ps in sets_on(buf) for p in ps.phantoms
                   if pid(p) not in gone)

    def erase(self, key):
        LOG.append(("erase", self.buf.bid, key))
        gone = GONE.setdefault(self.buf.bid, set())
        for ps in sets_on(self.buf):
            if ps.key == key:
                gone.update(pid(p) for p in ps.phantoms)

    def erase_by_id(self, phantom_id):
        gone = GONE.setdefault(self.buf.bid, set())
        if phantom_id in gone:
            IGNORED.append(phantom_id)
        else:
            gone.add(phantom_id)

    def assign(self, syntax):
        LOG.append(("syntax", self.buf.bid, syntax, drawn(self.buf)))
        self.syntax = syntax

    def update(self, phantoms):
        keep = {pid(p) for p in phantoms}
        for p in self.phantoms:
            if pid(p) not in keep:
                self.view.erase_phantom_by_id(pid(p))
        self.phantoms = list(phantoms)
    View.erase_phantoms = erase
    View.erase_phantom_by_id = erase_by_id
    View.assign_syntax = assign
    sublime.PhantomSet.update = update

    def erased_first(tab, since):
        log = LOG[since:]
        bid = tab.buf.bid
        erases = [i for i, e in enumerate(log)
                  if e == ("erase", bid, "pdfpane")]
        plains = [(i, e[3]) for i, e in enumerate(log)
                  if e[:3] == ("syntax", bid, PLAIN_TEXT)]
        return bool(erases and plains) and erases[0] < plains[0][0] \
            and plains[0][1] == 0, (erases[:1], plains[:1])

    def pages_up(tab):
        viewer = CORE[0].viewer.VIEWERS.get(tab.id())
        return viewer is not None and drawn(tab.buf) > 0

    def keeping(view):
        def retarget(p):
            if p != "":
                View.retarget(view, p)
        return retarget

    # The saving branch last: it leaves its tab stuck, with no Viewer at
    # the next load (S-4).
    for branch in ("normal", "could not take off", "saving"):
        settle(loaded)
        CORE[0] = live()
        # The buffer holds what PdfPane writes (this model's otherwise
        # always holds 7 lines): inline pages push nothing over a buffer
        # that is not one line per page.
        for tab in TABS:
            holds_its_text(tab)
            CORE[0].viewer.VIEWERS[tab.id()].apply_phantoms()
        up = all(pages_up(tab) for tab in TABS)
        viewers = [live().viewer.VIEWERS[tab.id()] for tab in TABS]
        since, errors, ignored = len(LOG), len(printed), len(IGNORED)
        if branch == "normal":
            off()
        elif branch == "saving":
            add_mark(TAB1)
            save(TAB1, inside=off)
        else:
            TAB1.retarget = keeping(TAB1)
            off()
            del TAB1.retarget
        first, seen = erased_first(TAB1, since)
        check("fo7 (a) %s: the pages erased before Plain Text, none drawn "
              "under it" % branch, up and first and TAB1.syntax == PLAIN_TEXT,
              "pages up %s, first erase / (plain, drawn) at %r" % (up, seen))
        # Each branch by its own record: the normal end takes the tab off
        # (no name, the record); one that could not stays named at its PDF
        # with the record set before the retarget; a save open keeps its
        # name and gets no record.
        record = TAB1.settings().get("pdf_pane_detached")
        want = {"normal": (None, P1), "could not take off": (P1, P1)}.get(
            branch, (TAB1.file_name() or "?", None))
        check("fo7 (a) %s: the branch it is" % branch,
              (TAB1.file_name(), record) == want, (TAB1.file_name(), record))
        # The core's close erases by the key again (the apply_phantoms CPU
        # fix, B-6: no erase by id, so no id to ignore): a second erase of
        # the key after the detach's, harmless on a buffer already bare.
        erases = [e for e in LOG[since:]
                  if e == ("erase", TAB1.buf.bid, "pdfpane")]
        check("fo7 (b) %s: the core's close after it raised nothing, left no "
              "phantom, erased the key again" % branch,
              len(printed) == errors
              and all(not viewer.ps.phantoms for viewer in viewers)
              and len(erases) >= 2 and len(IGNORED) == ignored,
              "%d raised, %r left, %d erases of the key, %d ignored"
              % (len(printed) - errors,
                 [len(viewer.ps.phantoms) for viewer in viewers],
                 len(erases), len(IGNORED) - ignored))
        if branch != "saving":
            reload_boot()
    tb.print_exc = real_print_exc

elif ROUTE == "x-giveback-caption":
    # The caption sweep: a detached tab that also carries pdf_pane_caption,
    # given back (D-3'', then its trailing give_back_caption): named at its
    # PDF, its caption the PDF's name, in both modes -- caption() puts back
    # a name its set_name cleared. Checked at the give back itself, before
    # prepare_view's retarget test could name it again.
    views = TAB1.buffer().views()
    boot()._detach_group(views)
    check("detached: off its PDF, the record kept", TAB1.file_name() is None
          and TAB1.settings().get("pdf_pane_detached") == P1,
          (TAB1.file_name(), TAB1.settings().get("pdf_pane_detached")))
    TAB1.settings().set("pdf_pane_caption", True)
    since = len(SET_NAMES)
    boot()._give_back_group(views)
    check("given back: named at v.pdf, showing v.pdf, the mark gone, no "
          "caption set on it once named (K-CAP)", TAB1.file_name() == P1
          and displayed_caption(TAB1) == "v.pdf"
          and not TAB1.settings().get("pdf_pane_caption")
          and not captions_on_named(TAB1, since),
          (TAB1.file_name(), TAB1.name(), captions_on_named(TAB1, since)))

elif ROUTE == "x-prepare-caption":
    # K-CAP: a restored tab named at its PDF, its caption mark left over,
    # attached: prepare_view's give_back_caption sets no caption on it (it
    # is named) and only erases the mark; named at its PDF, no C.
    P3 = os.path.join(FILES, "r.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TAB3 = View(WIN, P3)
    TAB3.settings().set("pdf_pane_caption", True)
    since = len(SET_NAMES)
    live().viewer.prepare_view(TAB3, P3)
    check("attached: named at r.pdf, showing r.pdf, its caption untouched, "
          "the mark erased", TAB3.file_name() == P3
          and displayed_caption(TAB3) == "r.pdf"
          and not TAB3.settings().get("pdf_pane_caption")
          and not captions_on_named(TAB3, since),
          (TAB3.file_name(), TAB3.name(), captions_on_named(TAB3, since)))

elif ROUTE == "x-nametab-caption":
    # The landed caption at the post (K-CAP's measured exception): the
    # put-back after a completed diverted save (name_tab), on a tab whose
    # caption differs: the PDF's name as its caption, then named at v.pdf,
    # no C (the tail).
    add_mark(TAB1)
    for view in TAB1.buffer().views():
        view._name = "another caption"
    since = len(SET_NAMES)
    save(TAB1)
    calls = [(text, hook, caller) for vid, _name, text, hook, caller, *_r
             in SET_NAMES[since:] if vid == TAB1.id()]
    check("after the save's put-back: captioned v.pdf in the post by "
          "name_tab, then named at v.pdf", TAB1.file_name() == P1
          and displayed_caption(TAB1) == "v.pdf"
          and calls == [("v.pdf", "post", "name_tab")],
          (TAB1.file_name(), TAB1.name(), calls))

elif ROUTE == "x-saveas-adopt-caption":
    # The Save As's adopt, the site itself (K-CAP's measured exception).
    # Sublime's Save As has named the view at the target and written it
    # (its state is the target's); the Viewer's flush_pending(into=) writes
    # the copy, captions the tab after it, and retargets: named at the
    # target, no C. (This model's Save As stops earlier, at "has not finished loading";
    # savenet_probe models the whole Save As.)
    target = os.path.join(FILES, "t.pdf")
    add_mark(TAB1)
    with open(target, "w") as f:            # Sublime's write of the buffer
        f.write(TAB1.text)
    for view in TAB1.buffer().views():
        view._file = target
    TAB1.buf.recorded = target
    since = len(SET_NAMES)
    live().viewer.VIEWERS[TAB1.id()].flush_pending(into=target)
    check("the Save As adopted its target: the copy's name as its caption "
          "(landed, at the post), named at t.pdf, a PDF there",
          TAB1.file_name() == target and pdf_head(target)
          and captions_on_named(TAB1, since) == [(target, "t.pdf")]
          and [e[4] for e in SET_NAMES[since:]] == ["flush_pending"]
          and displayed_caption(TAB1) == "t.pdf",
          (TAB1.file_name(), TAB1.name(), captions_on_named(TAB1, since)))

elif ROUTE == "x-open-caption":
    # The caption sweep: a new PdfPane tab (_open_pdf: new_file, the
    # caption, then prepare_view's retarget): named at its PDF.
    P3 = os.path.join(FILES, "r.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    before = set(map(id, WIN.views()))
    live().viewer._open_pdf(WIN, P3, False, None)
    made = [view for view in WIN.views() if id(view) not in before]
    # K8: the caption set while nameless; prepare_view's retarget then
    # makes name() read "" and the tab show its file's leaf, as on 4213.
    check("a new tab named at r.pdf, showing r.pdf, name() reading ''",
          len(made) == 1 and made[0].file_name() == P3
          and made[0].name() == "" and displayed_caption(made[0]) == "r.pdf",
          [(view.file_name(), view.name()) for view in made])

elif ROUTE == "x-refused-no-c":
    # K-CAP (sitting 2's regression): S-5's refusal of a dirty held stuck
    # tab, pre and post -- U only, no C, in both modes: no caption inside
    # its pre, so Sublime's file state stays, and the put-back is clean of
    # a box.
    fake_holds()
    HELD[8001] = P1                         # the dead generation's hold
    plant_stuck(TAB1, P1, P1)
    taken = count_stuck_saves()
    before = sha(P1)
    TAB1.dirty = True
    written = save(TAB1)
    check("S-5 took it, refused (U), and put it back at v.pdf", taken ==
          [TAB1.id()] and written is None and TAB1.file_name() == P1
          and sha(P1) == before, (taken, written, TAB1.file_name()))

elif ROUTE == "x-nametab-no-c":
    # K-CAP: a refused T-child's put-back through name_tab, on a dirty tab
    # (a restored keyed tab with marks and no Viewer): no C in both modes.
    # No revert: on 4213 this put-back never gave a C (V312-2, K2).
    P3 = os.path.join(FILES, "a.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TAB3 = View(WIN, P3)
    TAB3.settings().set("pdf_pane_pending", [dict(MIRROR_ITEM)])
    TAB3.dirty = True
    before = sha(P3)
    written = save(TAB3)
    check("refused (U), put back at a.pdf through name_tab", written is None
          and TAB3.file_name() == P3 and sha(P3) == before,
          (written, TAB3.file_name()))

elif ROUTE == "x-k-cap":
    # K-CAP over a full off/on with a stuck, a gap, a detached and a
    # nameless tab: set_name is called only on views with no file name (the
    # model logs each call with file_name()). Then K6: a detached tab saved
    # as his own file while off is left there by the give back, its records
    # dropped, with a line.
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    P3 = os.path.join(FILES, "d.pdf")
    P4 = os.path.join(FILES, "n.pdf")
    for path in (P3, P4):
        shutil.copy(os.path.join(FIX, "outline.pdf"), path)
    TAB3, TAB4 = View(WIN, P3), View(WIN, P4)
    live().viewer.rebuild_views()
    settle(lambda: loaded_tab(TAB3) and loaded_tab(TAB4))
    plant_stuck(TAB2, REFUSAL, None)        # stuck
    add_mark(TAB1)                          # gap: an off inside its save
    TAB4.retarget("")                       # nameless
    since = len(SET_NAMES)
    save(TAB1, inside=off)
    reload_boot()
    settle(lambda: loaded_tab(TAB3))
    # K-CAP: a named view captioned only inside a post, by the two landed
    # sites (name_tab, the Save As adopt), and never a stuck one.
    named = [entry for entry in SET_NAMES[since:] if entry[1] is not None
             and not (entry[3] == "post" and entry[4] in (
                 "name_tab", "flush_pending") and not entry[5])]
    check("over the off/on, set_name only on views with no file name (or "
          "the landed captions at a post)", not named
          and len(SET_NAMES) > since, named)
    check("the detached tab captioned while off, then given back at d.pdf",
          TAB3.file_name() == P3, (TAB3.file_name(), TAB3.name()))
    # K6
    off()
    check("K6: d.pdf's tab detached", detached(TAB3, P3))
    his = os.path.join(FILES, "his.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), his)
    TAB3.retarget(his)                      # his Save As while off, done
    said = console(reload_boot)
    check("K6: the give back left it at his file and said so, its records "
          "dropped", "was saved as" in said and his in said
          and TAB3.settings().get("pdf_pane_detached") is None,
          (said[-300:], TAB3.settings().get("pdf_pane_detached")))
    say("  K6: where prepare_view then left it (RP-4, recorded)",
        TAB3.file_name())

elif ROUTE == "x-refused-twice-no-c":
    # G-K3: two refused saves of a dirty held stuck tab, each judged at its
    # own last post: no C after the first, none after the second (a later
    # save's pre, retargeting to REFUSAL, must not erase the first's C).
    fake_holds()
    HELD[8001] = P1                         # the dead generation's hold
    plant_stuck(TAB1, P1, P1)
    for time_ in ("first", "second"):
        since = len(C_AT_POSTS)
        TAB1.dirty = True
        written = save(TAB1)
        check("the %s refused save: U, back at v.pdf, no C at its post"
              % time_, written is None and TAB1.file_name() == P1
              and not C_AT_POSTS[since:],
              (written, TAB1.file_name(), C_AT_POSTS[since:]))

elif ROUTE == "stuck-saveas-off":
    # S-5' (B44): an API Save As of a stuck REFUSAL tab renames it with no
    # pre and no post (R-2, 4/4); the unload puts it back at its resting
    # place, so a ctrl+s while PdfPane is off gets Sublime's Save As dialog
    # and writes nothing. (a) Onto t.pdf, a new file (the measured shape);
    # (b) onto v.pdf itself; (c) onto his own existing file: left there
    # (F4); (d) a stuck save in flight at the unload has a record: never
    # retargeted (K-2). Revert: no S-5' ((a): t.pdf made with page lines;
    # (b): page lines over v.pdf).
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    T = os.path.join(FILES, "t.pdf")
    HIS = os.path.join(FILES, "his.txt")     # his own file, not a PDF
    with open(HIS, "w") as f:
        f.write("his own file\n")
    for arm, onto in (("(a) onto t.pdf", T), ("(b) onto v.pdf", P1),
                      ("(c) onto his own file", HIS)):
        plant_stuck(TAB1, REFUSAL, REFUSAL)
        TAB1.dirty = True
        TAB1.retarget(onto)                 # the API Save As: no pre, no post
        check("%s: the precondition -- named at the target, no record"
              % arm, TAB1.file_name() == onto
              and TAB1.buffer_id() not in live().viewer.SAVES,
              (TAB1.file_name(), TAB1.buffer_id() in live().viewer.SAVES))
        before = {path: sha(path) for path in (P1, HIS)}
        off()
        rests = HIS if onto == HIS else REFUSAL
        check("%s: after the off, the tab rests at %s" % (
            arm, os.path.basename(rests)), TAB1.file_name() == rests,
            TAB1.file_name())
        written = save(TAB1)                # ctrl+s while PdfPane is off
        if onto == HIS:
            say("  %s: his own file, as he chose (F4, declared)" % arm,
                written)
        else:
            check("%s: a ctrl+s while off: Sublime's Save As dialog, nothing "
                  "written, t.pdf not made, v.pdf unchanged" % arm,
                  written is None and not os.path.exists(T)
                  and sha(P1) == before[P1], (written, os.path.exists(T)))
        reload_boot()
        settle(lambda: loaded_tab(TAB2))
    # (e) S-5′'s retarget refused (an API that grew a guard): the tab still
    # names v.pdf, and S2's line says not to save it.
    plant_stuck(TAB1, REFUSAL, REFUSAL)
    TAB1.retarget(P1)
    real_retarget = TAB1.retarget

    def refusing(path, real=real_retarget):
        if path == REFUSAL:
            raise RuntimeError("planted: the retarget is refused")
        real(path)
    TAB1.retarget = refusing
    said = console(off)
    TAB1.retarget = real_retarget
    check("(e) S-5′'s retarget refused: the tab still at v.pdf, and S2's line",
          TAB1.file_name() == P1 and "could not take v.pdf off this tab -- do "
          "not save it until PdfPane runs again" in said, said[-300:])
    TAB1.retarget(REFUSAL)                  # the row's own clean-up
    reload_boot()
    settle(lambda: loaded_tab(TAB2))
    # (d) a stuck save in flight at the unload: it has a record (S-5's),
    # sits at REFUSAL from its pre, and the off retargets nothing (K-2).
    decoy = os.path.join(tempfile.gettempdir(), "pdfpane-save-planted.txt")
    with open(decoy, "w") as f:
        f.write("\n" * 7)
    plant_stuck(TAB1, decoy, decoy)
    moved = {}
    save(TAB1, inside=lambda: moved.update(retargets_across([TAB1], off)))
    check("(d) a stuck save in flight at the off: no retarget of it (K-2)",
          moved[TAB1.id()] == [], moved[TAB1.id()])

elif ROUTE == "b40-planted":
    # The control of B40's after-every-row check: a tab left at the real
    # REFUSAL, not stuck -- the check must fire.
    plant_at = View(WIN, P1)
    plant_at.retarget(live().pdfpane.PdfPaneListener.REFUSAL)

# ============================================ the removal (design rev 4.2)
#
# Every row's tabs are the start's two, v.pdf (TAB1, keyed, first in window
# order) and c.pdf (TAB2), loaded; Package Control's install (its metadata
# in the folder, or a zip row's own); the stub Package Control; close()'s
# events and pdf_pane_replace's text modelled (5a.1, 5a.3). Each row names
# its revert, which turns it red.

OURS_SCHEME = "Packages/User/PdfPane/Pages 303841 d8dee9.hidden-color-scheme"


def settle_a_little():
    """The load's timers run (its tabs here are closed, or asleep)."""
    sublime_plugin.synthesize_on_activated_async()
    for _ in range(10):
        sublime.drain()
        time.sleep(0.05)


def remove_event():
    """Package Control's Remove: its remove event set (package_disabler
    286), before the unload its ignored_packages save makes."""
    PC_EVENTS[("remove", PKG)] = "1.0.0"


def in_a_window(view):
    return any(view in window._views or view in window._transient
               for window in WINDOWS.values())


def kept_tab(view, pdf):
    """2.1(b): kept -- nameless, the removed caption, the mark, read-only,
    dirty, still in its window."""
    return (view.file_name() is None
            and view.name() == os.path.basename(pdf) + " (PdfPane removed)"
            and view.settings().get("pdf_pane_removed") is True
            and view.is_read_only() and view.is_dirty() and in_a_window(view))


def bar_of(view):
    """Every PdfPane status key that says something on `view`."""
    return {key: view.get_status(key) for key in boot_keys()
            if view.get_status(key)}


def boot_keys():
    return BOOT_MODULE[0].STATUS_KEYS


#: boot.py's module object, taken before the unload (on the 314 order the
#: loader pops it from sys.modules before its hook runs).
BOOT_MODULE = [boot()]


def threads_started(work):
    """The names of the threads `work()` starts on its own thread (a
    Viewer's render or text worker, already running, starts its next tool's
    readers on its own: not the unload's)."""
    started = []
    real = threading.Thread.start
    caller = threading.get_ident()

    def start(thread):
        if threading.get_ident() == caller:
            started.append(thread.name)
        return real(thread)
    threading.Thread.start = start
    try:
        work()
    finally:
        threading.Thread.start = real
    return started


def second_mark_unmirrored(tab):
    """A second mark the Viewer holds and its mirror does not yet (the
    plan's own mirror write is what counts it: speccheck 10)."""
    viewer = live().viewer.VIEWERS[tab.id()]
    viewer._save_pending = lambda: None
    try:
        viewer.note_at(1, 90.0, 90.0, "a second note")
    finally:
        del viewer._save_pending
    return viewer


def the_note(marks, pdf, copy=None):
    b = BOOT_MODULE[0]
    note = b.NOTE % b._held(marks, pdf)
    return note + (b.NOTE_COPY % copy if copy else "")


#: His files in Packages/User/PdfPane/ that must stay: one not a scheme,
#: and two schemes whose names only look like the generator's -- words
#: where the colours go, and seven hex digits (the generator writes six or
#: eight: scheme._COLOUR). A pattern looser than the design's turns a row
#: red (review F2 (a)).
HIS_SCHEMES = sorted(["My notes.txt",
                      "Pages mytheme darkish.hidden-color-scheme",
                      "Pages 303841f d8dee9.hidden-color-scheme"])


def plant_schemes():
    """Generated scheme files as PdfPane writes them, in Packages/User/
    PdfPane/: two of today's names, one an older PdfPane's or his edit
    (other text), one with alpha digits (sc4-5); and his files
    (HIS_SCHEMES)."""
    folder = os.path.join(sublime.packages_path(), "User", "PdfPane")
    os.makedirs(folder, exist_ok=True)
    ours = ["Pages 303841 d8dee9.hidden-color-scheme",
            "Pages ffffff 000000.hidden-color-scheme",
            "Pages 303841ff d8dee9ff.hidden-color-scheme"]
    for name in ours:
        with open(os.path.join(folder, name), "w") as f:
            f.write("{}\n" if "ffffff" not in name else "{\"his\": 1}\n")
    for name in HIS_SCHEMES:
        with open(os.path.join(folder, name), "w") as f:
            f.write("his\n")
    return folder, ours, HIS_SCHEMES


def plant_caches():
    """PdfPane's cache files and their temporary files, and one of
    Sublime's own caches beside them."""
    folder = os.path.join(sublime.cache_path(), "PdfPane")
    os.makedirs(folder, exist_ok=True)
    ours = ["places.json", "own-saves.json", "notices.json",
            "pdf-choices.json", "notices.json.tmp",
            "own-saves.json.k2j4.tmp"]
    for name in ours:
        with open(os.path.join(folder, name), "w") as f:
            f.write("{}")
    sublimes = os.path.join(folder, "PdfPane Pages.sublime-syntax.rcache")
    with open(sublimes, "w") as f:
        f.write("sublime's")
    return folder, ours, sublimes


def places_writes(core):
    """The places.json writes `core` makes from now on (its _cache_write)."""
    writes = []
    real = core.viewer._cache_write

    def write(name, value, unique=False):
        writes.append(name)
        return real(name, value, unique)
    core.viewer._cache_write = write
    return writes


if ROUTE in ("rm-clean", "rm-clean-false"):
    # RM-CLEAN (2.1(a), data-1, data-4, RC-1): Package Control's Remove with
    # clean tabs only -- v.pdf keyed FIRST in window order, its Split View
    # clone in a second window (that window's last view: it still reads
    # valid after its close), a transient preview of t.pdf, c.pdf carrying
    # the copy an earlier Save As kept. Every view closed, judged by
    # close()'s return, the clone before its keyed view: no key handed to
    # the clone, no late line, no thread; the kept copy named in the
    # console. False variant: close() refuses -- every tab stays detached,
    # "(PdfPane is off)", and nothing is counted closed. Reverts: keyed
    # views first (the attack's a2-pass-close) -> the clone keyed, a late
    # line; closed judged by is_valid() -> the clone's window's last view
    # reads open and its keyed tab is never closed.
    W2 = Window()
    CLONE = View(W2, None, buf=TAB1.buf)
    CLONE._file = P1
    P3 = os.path.join(FILES, "t.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    PEEK = View(WIN, P3, transient=True)
    KEPT = os.path.join(FILES, "kept-copy.pdf")
    shutil.copy(P2, KEPT)
    TAB2.settings().set("pdf_pane_saveas_kept", KEPT)
    if ROUTE == "rm-clean-false":
        CLOSE_RETURNS[0] = False
    remove_event()
    del STATUS[:]
    started = []
    out = console(lambda: started.extend(threads_started(off)))
    views = (TAB1, TAB2, CLONE, PEEK)
    if ROUTE == "rm-clean":
        check("rm-clean: every view closed (out of every window)",
              not [v.id() for v in views if in_a_window(v)],
              [v.id() for v in views if in_a_window(v)])
        log = [entry for entry in CLOSE_LOG if entry[0] == "pre_close"]
        check("rm-clean: the clone closed before its keyed view",
              log.index(("pre_close", CLONE.id()))
              < log.index(("pre_close", TAB1.id())), log)
        check("rm-clean: the window's last view still reads valid (RC-1), "
              "and counted closed", CLONE.is_valid() and "closed 4 PDF tabs"
              in out, (CLONE.is_valid(), out.splitlines()[-3:]))
        check("rm-clean: no key handed to the clone",
              CLONE.settings().get("pdf_pane_path") is None
              and not CLONE.settings().get("pdf_pane"),
              dict(CLONE.settings()))
        check("rm-clean: no late line, on the bar or in the console",
              "meanwhile" not in out
              and not [m for m in STATUS if "meanwhile" in m],
              (STATUS, [l for l in out.splitlines() if "meanwhile" in l]))
        check("rm-clean: no thread started", started == [], started)
        check("rm-clean: the copy c.pdf's Save As kept is named in the "
              "console", KEPT in out, out.splitlines()[-3:])
        check("rm-clean: no status line of ours (Package Control owns the "
              "bar)", STATUS == [], STATUS)
    else:
        check("rm-clean-false: every tab stays, detached as today",
              detached(TAB1, P1) and detached(TAB2, P2)
              and in_a_window(TAB1) and in_a_window(TAB2),
              [(t.file_name(), t.name()) for t in (TAB1, TAB2)])
        check("rm-clean-false: nothing counted closed",
              "closed 0 PDF tabs" in out, out.splitlines()[-3:])
        g_check("rm-clean-false")

elif ROUTE == "rm-clean-flip":
    # RM-CLEAN's flip (data-9a): v.pdf clean with its clone in a second
    # window; the clone's close (first: unkeyed) makes the buffer dirty.
    # The re-check before the next close keeps v.pdf, with a kept tab's
    # words: "changes not yet saved". Revert: drop the re-check -> v.pdf
    # closed.
    W2 = Window()
    CLONE = View(W2, None, buf=TAB1.buf)
    CLONE._file = P1
    real_close = CLONE._close_with_events

    def flipping(on_close):
        closed = real_close(on_close)
        TAB1.dirty = True               # his edit, at the clone's close
        return closed
    CLONE._close_with_events = flipping
    remove_event()
    off()
    check("rm-clean-flip: the clone closed", not in_a_window(CLONE))
    check("rm-clean-flip: v.pdf kept, not closed", kept_tab(TAB1, P1),
          (TAB1.file_name(), TAB1.name(), in_a_window(TAB1)))
    check("rm-clean-flip: its note says changes not yet saved",
          TAB1.text == the_note(0, P1)
          and "held changes not yet saved in" in TAB1.text, TAB1.text[:80])

elif ROUTE in ("rm-dirty", "rm-dirty-copy", "rm-dirty-twin", "rm-d7",
               "rm-reinstall", "rm-reinstall-hidden", "rm-reinstall-clone",
               "rm-savednote",
               "rm-dirty-stalecopy", "rm-dirty-one", "rm-savednote-one"):
    # RM-DIRTY (2.1(b), speccheck 10): v.pdf with a pending mark and the
    # Viewer one mark ahead of its mirror. Kept: nameless, the removed
    # caption, the mark, read-only, dirty; its text the note, N = 2 (the
    # plan's own mirror write), its PDF's path, "never save it over v.pdf";
    # the mirror holding both marks; no scheme key, no context menu; one bar
    # line. Reverts: no read-only lift -> the text is not the note; no plan
    # mirror write -> N = 1 and a mark lost.
    #   rm-dirty-copy (data-2): its Save As kept a copy -> the note and the
    #     line name it. Revert: drop the copy clause.
    #   rm-dirty-one: one mark -> the note and its line say "It is kept
    #     ... it comes back ... discards it ... the mark does not", where
    #     rm-dirty's two say "They ... them ... the marks do not", his
    #     decision's wording otherwise exactly. Reverts: the plural always
    #     -> rm-dirty-one red; the singular for every count -> rm-dirty red.
    #   rm-dirty-stalecopy (review F2 (b)): the pointer names a copy that is
    #     gone -> neither the note nor the line names it. Revert: drop
    #     _kept_copy's os.path.exists.
    #   rm-dirty-twin: a keyed twin of the buffer with a mirror of its own
    #     -> N is the sum. Revert: count the first keyed view only.
    #   rm-d7 (D7): dirty with nothing to write -> "changes not yet saved".
    #     Revert: count marks only -> "0 marks".
    #   rm-reinstall (RC-9's headless half; the note's premise): then the
    #     tree back and a load -> given back, a Viewer, both marks pending,
    #     page lines (not the note), dirty, the removed mark gone.
    #     rm-reinstall-hidden: the kept tab not in sight (asleep after the
    #     give-back): a Save All before it is seen leaves v.pdf as it was,
    #     and its first activation makes the note page lines. Reverts: the
    #     give-back's retarget skipped for a removed tab -> the note stays;
    #     the attach's buffer rebuild dropped -> the note stays.
    #     rm-reinstall-clone (review A2): with an unkeyed Split View clone
    #     in a second window, the clone's note wraps too and its wrap goes
    #     at the give-back. Reverts: wrap the keyed view only; unwrap the
    #     first view only -> red.
    #   rm-savednote-one: the same with one mark -> "1 mark was ... it is
    #     not" (revert: the plural always -> red).
    #   rm-savednote (data-4a): the kept tab saved as notes.txt, then a
    #     reinstall -> notes.txt keeps the note, no pdf_pane_* key on the
    #     tab, no Viewer, the K6 line. Revert: drop K6's erase for a removed
    #     tab -> a Viewer attaches to notes.txt.
    PRE = None
    if ROUTE in ("rm-dirty-one", "rm-savednote-one"):
        add_mark(TAB1)
    elif ROUTE != "rm-d7":
        add_mark(TAB1)
        viewer = second_mark_unmirrored(TAB1)
        PRE = (len(viewer.pending), len(TAB1.settings().get(
            "pdf_pane_pending") or []))
        check("the Viewer one mark ahead of its mirror", PRE == (2, 1), PRE)
    else:
        TAB1.dirty = True
    KEPT = None
    if ROUTE == "rm-dirty-copy":
        KEPT = os.path.join(FILES, "kept-copy.pdf")
        shutil.copy(P1, KEPT)
        TAB1.settings().set("pdf_pane_saveas_kept", KEPT)
    if ROUTE == "rm-dirty-stalecopy":
        TAB1.settings().set("pdf_pane_saveas_kept",
                            os.path.join(FILES, "gone-copy.pdf"))
    TWIN = None
    if ROUTE == "rm-dirty-twin":
        TWIN = View(WIN, P1, buf=TAB1.buf)
        TWIN.settings().set("pdf_pane_pending", [dict(MIRROR_ITEM)])
    CLONE = None
    if ROUTE == "rm-reinstall-clone":
        # The kept tab's Split View clone in a second window, unkeyed, as
        # y_everywhere dressed it (once: pdf_pane_view) -- no attach ever
        # dresses it again (the review's A2).
        CLONE = View(Window(), None, buf=TAB1.buf)
        CLONE._file = P1
        CLONE.ro = True
        for key, value in live().viewer.VIEW_SETTINGS.items():
            CLONE.settings().set(key, value)
        CLONE.settings().set("pdf_pane_view", True)
    TAB1.settings().set("color_scheme", OURS_SCHEME)
    check("the tab is read-only before", TAB1.is_read_only())
    remove_event()
    out = console(off)
    marks = {"rm-d7": 0, "rm-dirty-twin": 3, "rm-dirty-one": 1,
             "rm-savednote-one": 1}.get(ROUTE, 2)
    check("%s: kept (nameless, caption, mark, read-only, dirty)" % ROUTE,
          kept_tab(TAB1, P1), (TAB1.file_name(), TAB1.name(),
                               TAB1.is_read_only(), TAB1.is_dirty()))
    check("%s: its text is the note (N = %d)" % (ROUTE, marks),
          TAB1.text == the_note(marks, P1, KEPT), TAB1.text)
    check("%s: the note names the PDF's path and warns off saving over it"
          % ROUTE, P1 in TAB1.text and "never save it over v.pdf"
          in TAB1.text)
    if ROUTE == "rm-d7":
        check("rm-d7: changes not yet saved, never 0 marks",
              "held changes not yet saved in" in TAB1.text
              and "0 mark" not in TAB1.text, TAB1.text[:60])
        # D7's words spelled here: "they", never the one mark's "it"
        # (revert: one = count <= 1 -> red).
        check("rm-d7: the note and its line say they",
              all(w in TAB1.text for w in (
                  "They are kept in this tab only. Install PdfPane again and "
                  "they come\nback, ready to save",
                  "discards them. Saving it writes only",
                  "-- and the marks\ndo not come back after that."))
              and TAB1.get_status("pdfpane").endswith(
                  "They are kept in this tab only. Closing this tab (its "
                  "last view) discards them."), TAB1.text)
    else:
        check("%s: the mirror holds every mark" % ROUTE,
              len(TAB1.settings().get("pdf_pane_pending") or [])
              == (1 if ROUTE in ("rm-dirty-one", "rm-savednote-one")
                  else 2),
              TAB1.settings().get("pdf_pane_pending"))
    if ROUTE in ("rm-dirty-one", "rm-dirty"):
        # The words themselves, spelled here (not from boot's template).
        one = ROUTE == "rm-dirty-one"
        words = ([("It is kept in this tab only. Install PdfPane again and it "
                   "comes\nback, ready to save"),
                  "discards it. Saving this tab writes only",
                  "-- and the mark\ndoes not come back after that."]
                 if one else
                 [("They are kept in this tab only. Install PdfPane again and "
                   "they come\nback, ready to save"),
                  "discards them. Saving it writes only",
                  "-- and the marks\ndo not come back after that."])
        line = ("It is kept in this tab only. Closing this tab (its last view) "
                "discards it." if one else
                "They are kept in this tab only. Closing this tab (its last "
                "view) discards them.")
        check("%s: the note and its line say %s" % (
              ROUTE, "it, for one mark" if one else "they, for two"),
              all(w in TAB1.text for w in words)
              and TAB1.get_status("pdfpane").endswith(line),
              (TAB1.text, TAB1.get_status("pdfpane")))
    check("%s: the note wraps (word_wrap on: its path line is wider than "
          "a half pane, RC-7)" % ROUTE, TAB1.settings().get("word_wrap")
          is True, TAB1.settings().get("word_wrap"))
    check("%s: no scheme key and no context menu on it" % ROUTE,
          TAB1.settings().get("color_scheme") is None
          and TAB1.settings().get("context_menu") is None,
          (TAB1.settings().get("color_scheme"),
           TAB1.settings().get("context_menu")))
    line = BOOT_MODULE[0].NOTE_LINE % BOOT_MODULE[0]._held(marks, P1)
    if KEPT:
        line += BOOT_MODULE[0].NOTE_LINE_COPY % KEPT
    check("%s: one bar line, the note's first, keep and discard sentences"
          % ROUTE, bar_of(TAB1) == {"pdfpane": line}, bar_of(TAB1))
    if KEPT:
        check("rm-dirty-copy: the note and the line name the copy",
              KEPT in TAB1.text and KEPT in TAB1.get_status("pdfpane"))
    if ROUTE == "rm-dirty-stalecopy":
        check("rm-dirty-stalecopy: a copy that is gone is named nowhere",
              "gone-copy" not in TAB1.text and "gone-copy"
              not in TAB1.get_status("pdfpane") and "gone-copy" not in out,
              TAB1.get_status("pdfpane"))
    check("%s: the console names the kept tab" % ROUTE,
          "kept the tab of v.pdf" in out, out.splitlines()[-3:])
    if CLONE is not None:
        check("rm-reinstall-clone: the clone kept with its tab, its note "
              "wrapped too", in_a_window(CLONE)
              and CLONE.settings().get("word_wrap") is True,
              CLONE.settings().get("word_wrap"))
    if ROUTE in ("rm-reinstall", "rm-reinstall-hidden", "rm-reinstall-clone"):
        if ROUTE == "rm-reinstall-hidden":
            # Not in sight: the next load leaves it asleep (#6, W1).
            real_selected = WIN.selected_sheets_in_group
            WIN.selected_sheets_in_group = lambda group: [
                view.sheet() for view in WIN._views
                if view.valid and view is not TAB1]
            WIN.front = TAB2 if TAB2 in WIN._views else None
        PC_EVENTS.pop(("remove", PKG), None)
        before = sha(P1)
        reload_boot()
        if ROUTE == "rm-reinstall-hidden":
            settle(lambda: TAB1.file_name() == P1, 10)
            check("rm-reinstall-hidden: given back named, asleep with the "
                  "note", TAB1.file_name() == P1 and not loaded_tab(TAB1),
                  (TAB1.file_name(), loaded_tab(TAB1)))
            check("rm-reinstall-hidden: asleep, PdfPane's own word_wrap back "
                  "already (no attach has dressed it)",
                  TAB1.settings().get("word_wrap") is False,
                  TAB1.settings().get("word_wrap"))
            save_all()
            check("rm-reinstall-hidden: a Save All before it is seen leaves "
                  "v.pdf as it was", sha(P1) == before, sha(P1))
            WIN.selected_sheets_in_group = real_selected
            WIN.front = TAB1
            sublime_plugin.on_activated(TAB1.id())
            sublime_plugin.on_activated_async(TAB1.id())
        settle(lambda: loaded_tab(TAB1), 20)
        core = live()
        check("%s: given back (named, its caption gone, the page syntax)"
              % ROUTE, given_back(TAB1, P1), (TAB1.file_name(), TAB1.name(),
                                              TAB1.syntax))
        check("%s: a Viewer, both marks pending" % ROUTE, loaded_tab(TAB1)
              and len(core.viewer.VIEWERS[TAB1.id()].pending) == 2,
              loaded_tab(TAB1) and core.viewer.VIEWERS[TAB1.id()].pending)
        check("%s: page lines, not the note" % ROUTE,
              "PdfPane was removed" not in TAB1.text and TAB1.text.strip()
              == "", TAB1.text[:60])
        check("%s: dirty, the removed mark gone" % ROUTE, TAB1.is_dirty()
              and TAB1.settings().get("pdf_pane_removed") is None)
        check("%s: PdfPane's own word_wrap back (off)" % ROUTE,
              TAB1.settings().get("word_wrap") is False,
              TAB1.settings().get("word_wrap"))
        if CLONE is not None:
            check("rm-reinstall-clone: the clone's word_wrap back (off) too",
                  CLONE.settings().get("word_wrap") is False,
                  CLONE.settings().get("word_wrap"))
    if ROUTE in ("rm-savednote", "rm-savednote-one"):
        NOTES = os.path.join(FILES, "notes.txt")
        # His Save As of the nameless tab: Sublime writes its text there
        # and names the buffer.
        with open(NOTES, "w", newline="") as f:
            f.write(TAB1.text)
        for v in TAB1.buffer().views():
            v.dirty = False
        TAB1.retarget(NOTES)
        written = TAB1.text
        PC_EVENTS.pop(("remove", PKG), None)
        out = console(reload_boot)
        settle_a_little()
        with open(NOTES) as f:
            kept_text = f.read()
        check("%s: notes.txt keeps the note, never page lines" % ROUTE,
              kept_text == written, kept_text[:60])
        check("%s: no pdf_pane_* key on the tab" % ROUTE,
              not [k for k in TAB1.settings() if k.startswith("pdf_pane_")],
              [k for k in TAB1.settings() if k.startswith("pdf_pane_")])
        check("%s: no Viewer" % ROUTE, TAB1.id()
              not in live().viewer.VIEWERS, list(live().viewer.VIEWERS))
        said = ("v.pdf's 1 mark was in a tab saved as notes.txt while "
                "PdfPane was removed -- it is not in notes.txt"
                if ROUTE == "rm-savednote-one" else
                "v.pdf's 2 marks were in a tab saved as notes.txt while "
                "PdfPane was removed -- they are not in notes.txt")
        check("%s: the K6 line, 1 or N" % ROUTE, said in out,
              out.splitlines()[-4:])

elif ROUTE == "rm-dirty-named":
    # Review F2 (c): v.pdf dirty with a mark, and the detach's retarget
    # fails (the buffer stays named at v.pdf: "could not take v.pdf off
    # its PDF"). The note is never written into a buffer still named at
    # the PDF -- a save would put it there -- so its text stays the page
    # lines; its line still says what it holds. Revert: drop
    # _dress_kept's nameless guard -> the note in the named buffer.
    add_mark(TAB1)
    TAB1.retarget = lambda path: None   # Sublime refuses: still named
    pages = TAB1.text
    remove_event()
    out = console(off)
    check("rm-dirty-named: still named at v.pdf, not closed",
          TAB1.file_name() == P1 and in_a_window(TAB1), TAB1.file_name())
    check("rm-dirty-named: no note in the named buffer, its page lines kept",
          "PdfPane was removed" not in TAB1.text and TAB1.text == pages,
          TAB1.text[:60])
    check("rm-dirty-named: its line says what it holds",
          "held 1 mark not yet saved" in TAB1.get_status("pdfpane"),
          bar_of(TAB1))
    check("rm-dirty-named: the detach said it could not take it off",
          "could not take" in out, out.splitlines()[-4:])

elif ROUTE == "rm-orphan":
    # RM-ORPHAN (data-7): v.pdf's Split View clone left by Close Selected
    # Tabs (no hook ran: v.pdf's Viewer is an orphan), dirty, with no key
    # and no mirror -> kept with "cannot come back". Revert: promise the
    # comeback unconditionally.
    ORPHAN = View(WIN, None, buf=TAB1.buf)
    ORPHAN._file = P1
    ORPHAN.ro = True
    TAB1.valid = False                  # close_selected: no hook at all
    WIN._views.remove(TAB1)
    ORPHAN.dirty = True
    remove_event()
    off()
    check("rm-orphan: kept, nameless, captioned",
          ORPHAN.file_name() is None and in_a_window(ORPHAN)
          and ORPHAN.name() == "v.pdf (PdfPane removed)",
          (ORPHAN.file_name(), ORPHAN.name()))
    check("rm-orphan: the note says they cannot come back",
          ORPHAN.text == BOOT_MODULE[0].ORPHAN_NOTE, ORPHAN.text[:80])
    check("rm-orphan: and its line", ORPHAN.get_status("pdfpane")
          == BOOT_MODULE[0].ORPHAN_LINE, bar_of(ORPHAN))

elif ROUTE.startswith("rm-stuck"):
    # RM-STUCK (2.1(c2), C15): v.pdf stuck by an earlier reload (a dead
    # generation's mark of this process), in four kinds -- an interrupted
    # Save As's copy (C-7), marks in its mirror, resting held, plain. At a
    # removal: the record names its PDF, retarget("") THEN the caption
    # (K-CAP), the mark and the record kept, not closed; say_stuck's cause
    # plus "has since been removed", on every view, printed, never erased.
    #   rm-stuck-reinstall: a reinstall in the same session leaves it
    #     nameless, stuck, with say_stuck's own line, no retarget, and its
    #     caption its PDF's name (review F1; revert: no caption back in the
    #     give-back's stuck branch -> "(PdfPane removed)" stays).
    #   rm-stuck-restart: after a restart (a new process token) the mark is
    #     erased, the record gives the name back, the mirror the marks.
    # Reverts: keep the stuck tab named (rev 3) -> named after the removal;
    # caption before the retarget -> K-CAP's order red.
    kind = {"rm-stuck-copy": "copy", "rm-stuck-held": "held",
            "rm-stuck-plain": "plain"}.get(ROUTE, "marks")
    REFUSAL = live().pdfpane.PdfPaneListener.REFUSAL
    at = P1 if kind == "held" else REFUSAL
    if kind == "held":
        fake_holds()
        HELD[8000] = P1                 # the dead generation's hold
    plant_stuck(TAB1, at, at)
    if kind == "marks":
        TAB1.settings().set("pdf_pane_pending", [dict(MIRROR_ITEM)])
        TAB1.dirty = True
    COPY = None
    if kind == "copy":
        COPY = os.path.join(tempfile.gettempdir(), "pdfpane-saveas-x.pdf")
        shutil.copy(P1, COPY)
        mark = mark_of(TAB1)
        TAB1.settings().set("pdf_pane_saveas_copy",
                            [mark[0], mark[1], COPY, P2])
    TAB1.set_status("pdfpane", "a line of the dead generation")
    since = len(SET_NAMES)
    retargets = list(TAB1.retargets)
    remove_event()
    out = console(off)
    leaf = "v.pdf"
    cause = ("PdfPane: v.pdf was being saved when PdfPane reloaded, and "
             "PdfPane has since been removed. ")
    want = {"copy": "PdfPane: a Save As of v.pdf was interrupted when "
                    "PdfPane reloaded, and PdfPane has since been removed. "
                    "Your annotated PDF is in %s: copy that file over %s. "
                    "Close this tab without saving." % (COPY, P2),
            "marks": cause + "Its 1 mark is kept in this tab only; only "
                             "PdfPane can save it. Closing this tab "
                             "discards it.",
            "held": cause + "That save still holds v.pdf until Sublime "
                            "exits: restart Sublime before another program "
                            "writes it.",
            "plain": cause + "Close this tab."}[kind]
    check("%s: not closed, nameless, the removed caption" % ROUTE,
          in_a_window(TAB1) and TAB1.file_name() is None
          and TAB1.name() == leaf + " (PdfPane removed)",
          (TAB1.file_name(), TAB1.name()))
    check("%s: retarget(\"\") first, then the caption (K-CAP)" % ROUTE,
          TAB1.retargets[len(retargets):][-1:] == [""]
          and captions_on_named(TAB1, since) == [],
          (TAB1.retargets[len(retargets):], captions_on_named(TAB1, since)))
    check("%s: the mark and a record naming v.pdf kept" % ROUTE,
          type(mark_of(TAB1)) is list
          and TAB1.settings().get("pdf_pane_detached") == P1,
          (mark_of(TAB1), TAB1.settings().get("pdf_pane_detached")))
    check("%s: its line, said, and printed in full once" % ROUTE,
          TAB1.get_status("pdfpane_err") == want and out.count(want) == 1,
          (TAB1.get_status("pdfpane_err"), want, out.count(want)))
    check("%s: no other line of ours on it" % ROUTE,
          list(bar_of(TAB1)) == ["pdfpane_err"], bar_of(TAB1))
    if ROUTE == "rm-stuck-reinstall":
        PC_EVENTS.pop(("remove", PKG), None)
        retargets = list(TAB1.retargets)
        reload_boot()
        settle_a_little()
        check("rm-stuck-reinstall: stays nameless, stuck, no retarget",
              TAB1.file_name() is None and TAB1.retargets == retargets
              and live().viewer.stuck(TAB1),
              (TAB1.file_name(), TAB1.retargets[len(retargets):]))
        check("rm-stuck-reinstall: its caption is its PDF's name again, "
              "never \"(PdfPane removed)\" (review F1)",
              TAB1.name() == "v.pdf", TAB1.name())
        check("rm-stuck-reinstall: say_stuck's own line",
              "when PdfPane reloaded" in TAB1.get_status("pdfpane_err")
              and "has since been removed"
              not in TAB1.get_status("pdfpane_err"),
              TAB1.get_status("pdfpane_err"))
    if ROUTE == "rm-stuck-restart":
        PC_EVENTS.pop(("remove", PKG), None)
        sublime_plugin.__dict__["_pdfpane_process"] = "a new process"
        reload_boot()
        settle(lambda: loaded_tab(TAB1), 20)
        check("rm-stuck-restart: the old process's mark erased",
              mark_of(TAB1) is None, mark_of(TAB1))
        check("rm-stuck-restart: the record gave the name back",
              TAB1.file_name() == P1 and given_back(TAB1, P1),
              (TAB1.file_name(), TAB1.name()))
        check("rm-stuck-restart: the mirror gave the mark back",
              loaded_tab(TAB1)
              and len(live().viewer.VIEWERS[TAB1.id()].pending) == 1)

elif ROUTE == "rm-report":
    # RM-REPORT (2.1(d), data-3): a Report a bug tab still scratch becomes
    # a normal tab, its key erased. Revert: skip the step.
    REPORT = View(WIN, None)
    REPORT.scratch = True
    REPORT.settings().set("pdfpane_report_written", 0)
    remove_event()
    off()
    check("rm-report: the report tab is normal, its key gone, still open",
          not REPORT.is_scratch()
          and REPORT.settings().get("pdfpane_report_written") is None
          and in_a_window(REPORT), (REPORT.is_scratch(),
                                    dict(REPORT.settings())))

elif ROUTE in ("rm-files", "rm-files-hand"):
    # RM-FILES (2.2, 2.3, data-5, sc4-5): the generated scheme files (one an
    # older PdfPane's or his edit, one #rrggbbaa), a file of his beside
    # them; the four cache files and their temporary files, a cache of
    # Sublime's beside them. Package Control's route: every one of ours
    # gone, his and Sublime's stay, so both folders stay. The hand route
    # (the package gone with no event): the scheme files go, the cache
    # files stay. Revert: the 6-digit-only pattern -> the alpha file left.
    schemes, scheme_names, his = plant_schemes()
    caches, cache_names, sublimes = plant_caches()
    if ROUTE == "rm-files":
        remove_event()
    else:
        shutil.rmtree(TREE)             # the package deleted by hand
    out = console(off)
    left = sorted(os.listdir(schemes)) if os.path.isdir(schemes) else None
    check("%s: every scheme file of ours gone, his stays" % ROUTE,
          left == HIS_SCHEMES, left)
    cache_left = sorted(os.listdir(caches)) if os.path.isdir(caches) \
        else None
    if ROUTE == "rm-files":
        check("rm-files: every cache file of ours gone, Sublime's stays",
              cache_left == ["PdfPane Pages.sublime-syntax.rcache"],
              cache_left)
        check("rm-files: the console counts them",
              "deleted 3 scheme files and 6 cache files" in out,
              out.splitlines()[-3:])
    else:
        check("rm-files-hand: the cache files stay",
              set(cache_names) <= set(cache_left or []), cache_left)
        check("rm-files-hand: the console counts none deleted",
              "deleted 3 scheme files and 0 cache files" in out,
              out.splitlines()[-3:])

elif ROUTE == "rm-order":
    # RM-ORDER (2.2, RC-5): every scheme file deleted only once no view,
    # transient view or output panel -- PdfPane's or not -- names it. A
    # plain .py view and an `exec` panel wear one of ours too. Revert:
    # delete before the erase.
    schemes, scheme_names, his = plant_schemes()
    resource = OURS_SCHEME
    W2 = Window()
    PLAIN = View(W2, None)
    PLAIN._file = os.path.join(FILES, "a.py")
    PLAIN.settings().set("color_scheme", resource)
    EXEC = W2.create_output_panel("exec")
    EXEC.settings().set("color_scheme", resource)
    TAB2.settings().update({"color_scheme": "auto",
                            "light_color_scheme": resource,
                            "dark_color_scheme": resource.replace(
                                "303841 d8dee9", "ffffff 000000")})
    TAB1.dirty = True                   # kept: it stays open, wearing ours
    TAB1.settings().set("color_scheme", resource)
    named_at_delete = []
    real_remove = os.remove

    def remove(path, *a, **k):
        if path.endswith(".hidden-color-scheme"):
            name = "Packages/User/PdfPane/" + os.path.basename(path)
            wearing = [view.id() for window in WINDOWS.values()
                       for view in (window.views(include_transient=True)
                                    + [p for p, _u in
                                       window._panels.values()])
                       if name in view.settings().values()]
            if wearing:
                named_at_delete.append((os.path.basename(path), wearing))
        return real_remove(path, *a, **k)
    os.remove = remove
    remove_event()
    try:
        off()
    finally:
        os.remove = real_remove
    check("rm-order: no scheme file deleted while anything named it",
          named_at_delete == [], named_at_delete)
    check("rm-order: the files are gone", sorted(os.listdir(schemes))
          == HIS_SCHEMES, os.listdir(schemes))
    check("rm-order: the plain view, the exec panel and the kept tab wear "
          "none of ours, nor auto", not [
              (v.id(), k) for v in (PLAIN, EXEC, TAB1)
              for k in ("color_scheme", "light_color_scheme",
                        "dark_color_scheme") if v.settings().get(k)])

elif ROUTE in ("rm-places-event", "rm-places-nowhere", "rm-places-disable"):
    # RM-PLACES (2.3, scope-14, data-2): the event route writes no
    # places.json at the unload (and none is left); the hand route
    # ("nowhere") writes it, equal to the places before, and keeps
    # pdf-choices.json; a disable writes it, equal to before (control).
    # Revert: a boolean `removed` -> the nowhere arm loses the places.
    core = live()
    core.viewer.remember_page(P1, 7)
    core.viewer.remember_page(P2, 3)
    expected = dict(core.viewer.places())
    choices = os.path.join(sublime.cache_path(), "PdfPane",
                           "pdf-choices.json")
    os.makedirs(os.path.dirname(choices), exist_ok=True)
    with open(choices, "w") as f:
        json.dump({"records": []}, f)
    writes = places_writes(core)
    if ROUTE == "rm-places-event":
        remove_event()
    elif ROUTE == "rm-places-nowhere":
        shutil.rmtree(TREE)
    out = console(off)
    places = os.path.join(sublime.cache_path(), "PdfPane", "places.json")
    if ROUTE == "rm-places-event":
        check("rm-places-event: host.removed is 'event'",
              core.host.removed == "event", core.host.removed)
        check("rm-places-event: no places.json write at the unload, none "
              "left", "places.json" not in writes
              and not os.path.exists(places), (writes, os.path.exists(
                  places)))
    else:
        with open(places) as f:
            on_disk = json.load(f)
        check("%s: places.json written, equal to the places before"
              % ROUTE, "places.json" in writes and on_disk == expected,
              (writes, on_disk, expected))
        check("%s: pdf-choices.json kept" % ROUTE, os.path.exists(choices))
        if ROUTE == "rm-places-nowhere":
            check("rm-places-nowhere: host.removed is 'nowhere', one "
                  "status line", core.host.removed == "nowhere"
                  and STATUS[-1:] == ["PdfPane removed -- see the console"],
                  (core.host.removed, STATUS[-2:]))

elif ROUTE == "rm-panels":
    # RM-PANELS (2.5): PdfPane's seven panels in two windows destroyed,
    # Find All's results tab closed, the "looking for main.pdf" key on a
    # .tex view erased (the .tex stays). Revert: skip the panel step.
    W2 = Window()
    names = BOOT_MODULE[0].PANELS
    for window in (WIN, W2):
        for name in names:
            window.create_output_panel(name, unlisted=name.startswith(
                "pdfpane_"))
    W2.create_output_panel("exec")
    RESULTS = View(W2, None)
    RESULTS.scratch = True
    RESULTS.settings().set("pdf_pane_matches_tab", True)
    TEX = View(W2, None)
    TEX._file = os.path.join(FILES, "main.tex")
    TEX.set_status("pdfpane_findpdf", "PdfPane: looking for main.pdf")
    remove_event()
    off()
    check("rm-panels: no panel of ours left in either window",
          not [n for w in (WIN, W2) for n in w._panels if n in names],
          [(w.id(), sorted(w._panels)) for w in (WIN, W2)])
    check("rm-panels: another package's panel stays",
          "exec" in W2._panels)
    check("rm-panels: the results tab closed", not in_a_window(RESULTS))
    check("rm-panels: the .tex stays, its key erased", in_a_window(TEX)
          and not TEX.get_status("pdfpane_findpdf"), TEX._st)

elif ROUTE in ("rm-print", "rm-print-disable", "rm-print-fork"):
    # RM-PRINT (2.4, detect-9): two finished prints of this instance, in
    # the real order (printing's own unload, then the pass): a removal
    # leaves no print folder and no pdfpane-instance-*.lock; a disable
    # keeps the newest finished one (control). Revert: take=True -> the
    # lock left.
    #   rm-print-fork (2026-12-13, rm-print-disable's flake): the disable
    #   with a tool being started across the unload -- a child holding a
    #   copy of the instance lock's open file, as one does between its fork
    #   and its exec, the window made long. Its flock is the owner's, so a
    #   let-go and a second take was refused and the lock file stayed.
    #   Revert: printout.let_go_own_lock lets go first on POSIX too (as on
    #   Windows) -> the lock left.
    core = live()
    PRINTS = os.path.join(HERE, "prints")
    os.makedirs(PRINTS)
    core.printing.print_folder = lambda: PRINTS
    instance = core.printing.instance_id(take=True)
    po = core.printing.printout
    for n, created in ((1, 100.0), (2, 200.0)):
        job = os.path.join(PRINTS, po.JOB_PREFIX + "job%d" % n)
        os.makedirs(job)
        with open(os.path.join(job, po.MARKER), "w") as f:
            f.write(po.marker_text(created, "done", instance=instance))
    check("two finished prints and this instance's lock",
          len([n for n in os.listdir(PRINTS) if n.startswith(
              po.INSTANCE_PREFIX)]) == 1, sorted(os.listdir(PRINTS)))
    if ROUTE == "rm-print":
        remove_event()
    child = None
    if ROUTE == "rm-print-fork":
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            pass_fds=[core.printing._instance[1].fileno()])
    try:
        off()
        left = sorted(os.listdir(PRINTS))
        in_flight = child is not None and child.poll() is None
    finally:
        if child is not None:
            child.kill()
            child.wait()
    if ROUTE == "rm-print":
        check("rm-print: no print folder and no instance lock left",
              left == [], left)
    elif ROUTE == "rm-print-fork":
        check("rm-print-fork: the copy still held across the unload",
              in_flight)
        check("rm-print-fork: the newest finished print stays, no lock",
              left == [po.JOB_PREFIX + "job2"], left)
    else:
        check("rm-print-disable: the newest finished print stays, no lock",
              left == [po.JOB_PREFIX + "job2"], left)

elif ROUTE == "rm-late":
    # RM-LATE (2.5, data-6): a note panel open on v.pdf, answered after the
    # removal: "removed meanwhile", his text in the console; no
    # "reloaded", no "add it again". Revert: drop say_late's removed
    # branch.
    note_panel(TAB1, "my note")
    remove_event()
    off()
    del STATUS[:]
    out = console(lambda: WIN.enter())
    check("rm-late: the removed note line, his text in the console",
          STATUS == ["PdfPane was removed meanwhile -- your note text is in "
                     "the console"] and "my note" in out, (STATUS, out))
    check("rm-late: never reloaded or add it again",
          not [m for m in STATUS + [out] if "reloaded" in m
               or "add it again" in m], STATUS)

elif ROUTE == "rm-handoff":
    # RM-HANDOFF (2.5): a removal writes no hand-over, and drops one still
    # waiting. Revert: write the hand-over at a removal.
    remove_event()
    off()
    check("rm-handoff: no hand-over after a removal", handoff() is None,
          handoff() and sorted(handoff()))
    # A waiting one (a load that never took it), then a second removal.
    sys.modules[PKG]._pdfpane_handoff = {"format": -1, "views": {}}
    PC_EVENTS.pop(("remove", PKG), None)
    reload_boot()
    check("a load of another form drops it with a line",
          handoff() is None)
    sys.modules[PKG]._pdfpane_handoff = {"format": -1, "views": {}}
    remove_event()
    off()
    check("rm-handoff: a waiting hand-over is dropped at a removal",
          handoff() is None, handoff())

elif ROUTE == "rm-nocore":
    # RM-NOCORE (2.1(b) "No core"): core failed to import at this start, so
    # every tab was detached at its load; a removal then closes v.pdf
    # (clean), keeps c.pdf (dirty: caption, mark and line, no note -- no
    # command can write it), and deletes the scheme files by name. Revert:
    # run the pass only with core.
    TAB2.dirty = True
    TAB2.settings().set("pdf_pane_pending", [dict(MIRROR_ITEM)])
    schemes, scheme_names, his = plant_schemes()
    check("no core: both tabs detached at the load", live() is None
          and detached(TAB1, P1) and detached(TAB2, P2))
    remove_event()
    out = console(off)
    check("rm-nocore: v.pdf closed", not in_a_window(TAB1))
    check("rm-nocore: c.pdf kept, the removed caption, the mark, its line, "
          "no note", in_a_window(TAB2) and TAB2.name()
          == "c.pdf (PdfPane removed)"
          and TAB2.settings().get("pdf_pane_removed") is True
          and "held 1 mark not yet saved in" in TAB2.get_status("pdfpane")
          and "PdfPane was removed" not in TAB2.text,
          (TAB2.name(), bar_of(TAB2), TAB2.text[:40]))
    check("rm-nocore: the scheme files deleted by name",
          sorted(os.listdir(schemes)) == HIS_SCHEMES,
          os.listdir(schemes))

elif ROUTE == "rm-close-events":
    # RM-CLOSE-EVENTS (2.1(a), cal2 A): the pass's closes in the measured
    # order -- on_pre_close; for the view in front, on_deactivated of it and
    # on_activated of the next; on_close; on_close_buffer at a buffer's
    # last view -- and the kept note's edit (on_modified): nothing of
    # PdfPane acts. No hand-over, no places write, no y_everywhere, no
    # findpdf or discovery thread, no stuck line rewritten, no FIFO entry,
    # no raise; the _async pair is not delivered. (Control: host-failed-
    # start's activation after the failed start runs as today.) Reverts:
    # drop on_activated's gate -> y_everywhere runs at the next view before
    # the closed view's on_close; the gate keyed to `retired` -> the
    # control red.
    P3 = os.path.join(FILES, "t.pdf")
    shutil.copy(os.path.join(FIX, "outline.pdf"), P3)
    TAB3 = opened(P3)
    add_mark(TAB2)                      # c.pdf kept: it gets the note
    WIN.front = TAB1
    core = live()
    calls = []
    in_pass = [False]
    # The pass, by its name in boot (the after-build job's instrument too).
    real_pass = BOOT_MODULE[0]._removal_pass

    def timed_pass(*a, **k):
        in_pass[0] = True
        try:
            return real_pass(*a, **k)
        finally:
            in_pass[0] = False
    BOOT_MODULE[0]._removal_pass = timed_pass
    for module, names in ((core.viewer, (
            "y_everywhere", "wake_buffer", "adopt_survivor", "hand_over",
            "deactivated", "deactivated_async", "retry_on_activation",
            "stuck_keep_on_activation", "lists_parked_buffer_closed",
            "activated", "save_places", "_cache_write", "finish_hand_over",
            "with_backend_for")),
            (core.findpdf, ("activated",)),
            (core.findui, ("note_inactive", "note_active", "typed"))):
        for name in names:
            real = getattr(module, name)

            def recorded(*a, real=real, name=name, **k):
                answer = real(*a, **k)
                # on_pre_close is not gated: it asks hand_over, which names
                # no heir (the close order) -- that is no hand-over.
                if in_pass[0] and not (name == "hand_over" and answer is None):
                    calls.append((name, [e[0] for e in CLOSE_LOG][-1:]))
                return answer
            setattr(module, name, recorded)
    printed = []
    import traceback as _tb
    real_exc = _tb.print_exc
    _tb.print_exc = lambda *a, **k: (printed.append(1), real_exc(*a, **k))
    remove_event()
    started = []
    try:
        out = console(lambda: started.extend(threads_started(off)))
    finally:
        _tb.print_exc = real_exc
    say("  close log", CLOSE_LOG)
    kinds = [entry[0] for entry in CLOSE_LOG]
    check("rm-close-events: the closes fired their events in the measured "
          "order (an activation of the next view among them)",
          "activated" in kinds and "close_buffer" in kinds
          and kinds.index("activated") < kinds.index("close"), kinds)
    check("rm-close-events: the note's edit fired on_modified",
          "modified" in kinds, kinds)
    check("rm-close-events: nothing of PdfPane acted", calls == [], calls)
    check("rm-close-events: no thread, no raise", started == []
          and not printed and "Traceback" not in out, (started, printed))
    check("rm-close-events: the _async pair posted, delivered to no "
          "listener of ours", "activated_async" in kinds
          and calls == [], kinds)
    check("rm-close-events: v.pdf and t.pdf closed, c.pdf kept",
          not in_a_window(TAB1) and not in_a_window(TAB3)
          and kept_tab(TAB2, P2))

elif ROUTE == "rm-async-across":
    # RM-ASYNC-ACROSS (cal2 A's unexpected case): his tab's
    # on_activated_async enters before the unload (host.removed unset) and
    # its body resumes after the pass -- for v.pdf (clean: closed) and for
    # c.pdf (kept, detached, in _tried with a changed file: retry_wanted).
    # Nothing is written, said, reopened or kept, and nothing raises: every
    # side effect posts through host, retired by then (G-7). Revert: post
    # the reopen through the raw sublime.set_timeout -> c.pdf reopened.
    core = live()
    add_mark(TAB2)
    core.viewer._tried.add(TAB2.id())
    core.viewer._failed_at[TAB2.id()] = (0, 0)
    acts = []
    real_reopen, real_keep = core.viewer.reopen, core.viewer.stuck_keep
    core.viewer.reopen = lambda *a, **k: acts.append(("reopen", a))
    core.viewer.stuck_keep = lambda *a, **k: acts.append(("stuck_keep", a))
    gate, entered, errors = threading.Event(), [], []
    real_note = core.viewer.note_async_thread

    def held_at_first_call():
        entered.append(threading.get_ident())
        gate.wait(20)
        real_note()
    core.viewer.note_async_thread = held_at_first_call
    listener = [el for el in sublime_plugin.all_callbacks[
        "on_activated_async"] if type(el).__module__ == PKG
        + ".core.pdfpane"][0]

    def body(view):
        try:
            listener.on_activated_async(view)
        except Exception as e:
            errors.append(repr(e))
    threads = [threading.Thread(target=body, args=(tab,))
               for tab in (TAB1, TAB2)]
    for thread in threads:
        thread.start()
    end = time.time() + 10
    while len(entered) < 2 and time.time() < end:
        time.sleep(0.01)
    check("both entered before the unload", len(entered) == 2, entered)
    remove_event()
    off()
    seen = {tab.id(): (tab.file_name(), tab.name(), dict(tab.settings()),
                       dict(tab._st), tab.text) for tab in (TAB1, TAB2)}
    gate.set()
    for thread in threads:
        thread.join(20)
    for _ in range(5):
        sublime.drain()
        sublime.drain_delayed()
    after = {tab.id(): (tab.file_name(), tab.name(), dict(tab.settings()),
                        dict(tab._st), tab.text) for tab in (TAB1, TAB2)}
    check("rm-async-across: no reopen, no stuck_keep", acts == [], acts)
    check("rm-async-across: no view written, no line", after == seen,
          [k for k in after if after[k] != seen[k]])
    check("rm-async-across: nothing raised", errors == [], errors)
    check("rm-async-across: c.pdf kept, v.pdf closed",
          kept_tab(TAB2, P2) and not in_a_window(TAB1))

elif ROUTE in ("rm-zip-disable", "rm-zip-removed", "rm-zip-event",
               "rm-lateunload", "rm-corruptzip"):
    # The zip shape (5a.4, ds-3): PdfPane as Package Control installs it,
    # a .sublime-package in Installed Packages, loaded through the real
    # loader's PackagePathFinder, no folder in Packages.
    #   rm-zip-disable (RM-ZIP a): a disable -> today's detach, nothing
    #     closed or deleted. Revert: drop package_nowhere()'s zip half -> a
    #     false removal.
    #   rm-zip-event (review F2 (d)): Package Control's own shape -- the
    #     remove event set, the zip still there at the unload (its delete
    #     comes after) -> a removal on the "event" route: both tabs closed,
    #     our scheme and cache files deleted, his and Sublime's kept, no
    #     status line of ours. Revert: drop the event term -> no removal.
    #   rm-zip-removed (RM-ZIP b): the event set AND the zip already gone
    #     at the unload (never seen: RC-8) -- both terms hold, and the
    #     event's route wins: the cache files go too. (The zip gone with no
    #     event is rm-lateunload's shape.) Revert: package_nowhere() asked
    #     before the event -> the "nowhere" route, the cache files kept.
    #   rm-lateunload (RM-LATEUNLOAD, detect-2, RC-4): no event, the zip
    #     deleted by hand -> a removal on the "nowhere" route: tabs
    #     closed, the cache files kept, places.json written, one status
    #     line. Revert: drop the package_nowhere() term -> detach only.
    #   rm-corruptzip (RM-CORRUPTZIP, ds-4): the zip is bytes zipfile
    #     rejects, the loader still serves boot.py -> boot imports,
    #     unmanaged, today's detach. Revert: drop the try -> no import.
    b = BOOT_MODULE[0]
    check("%s: boot loaded from the zip" % ROUTE, b is not None
          and b.__file__ == os.path.join(ZIP_PATH, "boot.py")
          and not os.path.isdir(os.path.join(sublime.packages_path(), PKG)),
          b and b.__file__)
    managed = ROUTE != "rm-corruptzip"
    check("%s: MANAGED_AT_LOAD is %s, REMOVE_AT_LOAD False" % (
          ROUTE, managed), b is not None and b.MANAGED_AT_LOAD is managed
          and b.REMOVE_AT_LOAD is False,
          b and (b.MANAGED_AT_LOAD, b.REMOVE_AT_LOAD))
    schemes, scheme_names, his = plant_schemes()
    caches, cache_names, sublimes = plant_caches()
    core = live()
    if ROUTE in ("rm-zip-removed", "rm-lateunload"):
        core.viewer.remember_page(P1, 5)
        expected = dict(core.viewer.places())
        os.remove(ZIP_PATH)
    if ROUTE in ("rm-zip-removed", "rm-zip-event"):
        remove_event()
    del STATUS[:]
    off()
    if ROUTE in ("rm-zip-removed", "rm-zip-event"):
        check("%s: a removal on the event route, both tabs closed" % ROUTE,
              core.host.removed == "event" and not in_a_window(TAB1)
              and not in_a_window(TAB2), core.host.removed)
        check("%s: our scheme and cache files gone, his and Sublime's kept"
              % ROUTE, sorted(os.listdir(schemes)) == HIS_SCHEMES
              and sorted(os.listdir(caches)) == [os.path.basename(sublimes)],
              (os.listdir(schemes), os.listdir(caches)))
        check("%s: the zip as the row left it" % ROUTE,
              os.path.isfile(ZIP_PATH) == (ROUTE == "rm-zip-event"))
        check("%s: no status line of ours" % ROUTE, STATUS == [], STATUS)
    elif ROUTE == "rm-lateunload":
        check("%s: a removal on the hand route" % ROUTE,
              core.host.removed == "nowhere" and not in_a_window(TAB1)
              and not in_a_window(TAB2), core.host.removed)
        check("%s: the scheme files gone, the cache files kept" % ROUTE,
              sorted(os.listdir(schemes)) == HIS_SCHEMES
              and set(cache_names) <= set(os.listdir(caches)))
        with open(os.path.join(caches, "places.json")) as f:
            check("%s: places.json written" % ROUTE,
                  json.load(f) == expected)
        check("%s: one status line" % ROUTE,
              STATUS == ["PdfPane removed -- see the console"], STATUS)
    else:
        check("%s: today's detach, nothing closed" % ROUTE,
              detached(TAB1, P1) and detached(TAB2, P2)
              and in_a_window(TAB1) and in_a_window(TAB2),
              [(t.file_name(), t.name()) for t in TABS])
        check("%s: nothing deleted" % ROUTE,
              set(scheme_names) <= set(os.listdir(schemes))
              and set(cache_names) <= set(os.listdir(caches)))
        g_check(ROUTE)

elif ROUTE in ("rm-override", "rm-bootgone", "rm-unmanaged", "rm-upgrade",
               "rm-stale", "rm-routes-missing", "rm-routes-raises",
               "rm-routes-unmanaged"):
    # The unloads that are NOT a removal: each gives today's detach, and
    # nothing is closed or deleted.
    #   rm-override (RM-OVERRIDE, data-5): his managed folder over the zip,
    #     the folder removed (the zip stays). Revert: drop
    #     package_nowhere()'s zip half.
    #   rm-bootgone (RM-BOOTGONE, scope-2): a managed folder, boot.py
    #     deleted, the folder and core/ stay. Revert: test boot.py instead
    #     of the package's places.
    #   rm-unmanaged (RM-UNMANAGED, detect-1): a dev tree, no metadata,
    #     removed before the unload. Revert: drop the MANAGED_AT_LOAD term.
    #   rm-upgrade (RM-UPGRADE, detect-3): pre_upgrade set and the package
    #     nowhere (the swap's gap). Revert: drop the pre_upgrade term.
    #   rm-stale (RM-STALE, detect-5): the remove event set at load, then
    #     a disable. Revert: drop REMOVE_AT_LOAD.
    #   rm-routes-missing / -raises (RM-ROUTES, C9''): the event cannot be
    #     read -- no Package Control, its injector raising -- so no removal,
    #     and no traceback.
    #   rm-routes-unmanaged (RM-ROUTES): a dev tree with the event set:
    #     Package Control is never imported. Revert: ask pc_event before
    #     the managed term -> imported.
    schemes, scheme_names, his = plant_schemes()
    if ROUTE == "rm-override":
        check("rm-override: loaded from his folder, managed, the zip there",
              BOOT_MODULE[0].ROOT == TREE and BOOT_MODULE[0].MANAGED_AT_LOAD
              and os.path.isfile(ZIP_PATH))
        shutil.rmtree(TREE)
    elif ROUTE == "rm-bootgone":
        os.remove(os.path.join(TREE, "boot.py"))
    elif ROUTE in ("rm-unmanaged", "rm-upgrade"):
        shutil.rmtree(TREE)
        if ROUTE == "rm-upgrade":
            PC_EVENTS[("pre_upgrade", PKG)] = "1.0.0"
    elif ROUTE != "rm-stale":
        remove_event()
    if ROUTE == "rm-stale":
        check("rm-stale: REMOVE_AT_LOAD", BOOT_MODULE[0].REMOVE_AT_LOAD
              is True)
    core = live()
    out = console(off)
    check("%s: not a removal (host.removed unset)" % ROUTE,
          core.host.removed is None, core.host.removed)
    check("%s: today's detach, nothing closed" % ROUTE,
          detached(TAB1, P1) and detached(TAB2, P2) and in_a_window(TAB1)
          and in_a_window(TAB2), [(t.file_name(), t.name()) for t in TABS])
    check("%s: no scheme file deleted" % ROUTE,
          set(scheme_names) <= set(os.listdir(schemes)))
    check("%s: no traceback" % ROUTE, "Traceback" not in out, out[-400:])
    if ROUTE in ("rm-unmanaged", "rm-routes-unmanaged"):
        check("%s: Package Control never imported" % ROUTE,
              PC_IMPORTS == [], PC_IMPORTS)
    g_check(ROUTE)

elif ROUTE == "rm-routes-stub":
    # RM-ROUTES (C9''): the event read through the import -> a removal.
    remove_event()
    core = live()
    off()
    check("rm-routes-stub: Package Control imported, the event read: a "
          "removal", PC_IMPORTS and core.host.removed == "event"
          and not in_a_window(TAB1), (PC_IMPORTS, core.host.removed))


# B40, after every row: no PdfPane data in any PDF the row made under
# FILES (each head is %PDF), not only P1 and P2;
# no buffer left at a decoy or at REFUSAL but a stuck tab's; no hold of
# PdfPane's open but at a stuck tab's name. REFUSAL is the product's own,
# read once at the start, never recomputed.
def _stuck_here(view):
    mark = view.settings().get("pdf_pane_save_open")
    core = live()
    return type(mark) is list and len(mark) >= 2 and (
        core is None or mark[1] != core.pdfpane.sublime.GENERATION)


def _parked(name):
    leaf = os.path.basename(name or "")
    return bool(name) and (name == REFUSAL_AT_START or (
        leaf.startswith("pdfpane-save-") and leaf.endswith(".txt")))


left = [v.file_name() for v in WIN.views(include_transient=True)
        if _parked(v.file_name()) and not _stuck_here(v)]
# A stuck tab's PDF stays held until the process exits (S-3), wherever the
# tab rests: its hold is the exempt one.
open_holds = [p for p in HELD.values()
              if not any(_stuck_here(v) and p in (
                  v.file_name(), v.settings().get("pdf_pane_path"))
                  for v in WIN.views(include_transient=True))]
def row_pdfs():
    """Every PDF the row made under FILES, not only P1 and P2."""
    return sorted(os.path.join(folder, leaf)
                  for folder, _dirs, leaves in os.walk(FILES)
                  for leaf in leaves if leaf.lower().endswith(".pdf"))


pdfs = row_pdfs()
def _as_planted(path):
    if path not in NOT_A_PDF:
        return pdf_head(path)
    with open(path, "rb") as f:
        return f.read() == NOT_A_PDF[path]


not_pdf = [p for p in pdfs if not _as_planted(p)]
# G2: P1 and P2 hold exactly the bytes they had at the row's start, or at
# his last save of their own tab (save() moves EXPECTED, nothing else).
moved = [p for p, want in EXPECTED.items()
         if not os.path.exists(p) or sha(p) != want]
check("B40: no PdfPane data in any PDF, nothing parked, no hold open",
      P1 in pdfs and P2 in pdfs and not not_pdf and not moved and not left
      and not open_holds, (not_pdf, moved, left, open_holds))

if ROUTE.startswith("stuck-"):
    # B30, after every stuck-* row: every stuck tab's name is safe with no
    # guard -- a decoy, REFUSAL, or its PDF under a hold kept until exit.
    # PdfPane off, every tab dirty, Save All: no PDF of the row changes.
    after = {path: sha(path) for path in row_pdfs()}
    if live() is not None:
        off()
    for tab in WIN.views():
        tab.dirty = True
    save_all()
    check("B30: with no guard, a Save All after the row writes nothing at "
          "any PDF", all(sha(path) == was for path, was in after.items()),
          [(os.path.basename(p), sha(p)) for p in after])

# K3, judged at the row's end: no "changed on disk" box.
C_BOXES, C_UNMEASURED = [], []
_pending = list(C_AT_POSTS) + [
    b.pending_c for b in {id(v.buf): v.buf for v in VIEWS.values()
                          if v.valid}.values()
    if b.pending_c is not None and b.pending_c not in C_AT_POSTS]
for _c in _pending:
    _recorded = _c[1]
    (C_UNMEASURED if _recorded is not None and not os.path.exists(
        _recorded) else C_BOXES).append(_c)
if C_UNMEASURED:
    say("  K3 UNMEASURED (not judged): dirty retargets off a missing path",
        C_UNMEASURED)
check("K3: no C box (a dirty retarget onto a file its state is not of)",
      not C_BOXES, C_BOXES)

gc.collect()
print("")
print("%d FAILED" % len(FAILED) if FAILED else "ALL PASS")
sys.stdout.flush()
os._exit(1 if FAILED else 0)

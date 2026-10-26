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
import os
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
    ("j8", "pass"),
    ("init-raises-unvouched", "pass"),
    ("mixin-raises", "pass"),
    ("command-anywhere", "pass"),
    ("leak-offon", "pass"),
    ("l8-no-effects", "pass"),
    ("l8-planted", "control"),
]
ORDERS = ("314", "33")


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
    try:
        shutil.copytree(repo, os.path.join(folder, PKG), symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "docs",
                                                      "__pycache__"))
        shutil.copy(os.path.join(repo, "tools", "harness", "sublime.py"),
                    folder)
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
                print("\n".join("    " + line
                                for line in out.splitlines()[-25:]))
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
TREE = os.path.join(HERE, PKG)

import sublime                                   # noqa: E402  the harness fake

api = types.ModuleType("sublime_api")
api.lib_path = None
api.window_active_view = lambda wid: WIN.active_view().id()
sys.modules["sublime_api"] = api
import sublime_plugin                            # noqa: E402  4213's own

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
sublime.error_message = lambda m: STATUS.append("ERROR " + m)


class Sel(list):
    def clear(self): del self[:]
    def add(self, r): self.append(r)


class View:
    _next = [10]

    def __init__(self, window, path):
        View._next[0] += 1
        self._id = self.view_id = View._next[0]
        self._w = window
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
        VIEWS[self._id] = self
    def id(self): return self._id
    def buffer_id(self): return 1000 + self._id
    def is_valid(self): return self.valid
    def is_primary(self): return True
    def window(self): return self._w
    def settings(self): return self._s
    def line_height(self): return 18.0
    def viewport_position(self): return (0.0, self.y)
    def viewport_extent(self): return (900.0, 700.0)
    def layout_extent(self): return (900.0, 40000.0)
    def set_viewport_position(self, p, a=True): self.y = p[1]
    def text_point(self, r, c): return r * 12
    def rowcol(self, p): return (p // 12, 0)
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def get_status(self, k): return self._st.get(k, "")
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def style_for_scope(self, s): return {}
    def size(self): return len(self.text)
    def substr(self, r): return ""
    def sel(self): return self._sel
    def set_read_only(self, ro): self.ro = ro
    def is_read_only(self): return self.ro
    def run_command(self, n, a=None):
        # A rewrite of the whole buffer puts the viewport at the top, as a
        # replaced buffer does in the editor.
        if n == "pdf_pane_replace":
            self.y = 0.0
    def set_name(self, n): self._name = n
    def name(self): return self._name
    def file_name(self): return self._file
    def set_scratch(self, v): self.scratch = v
    def is_scratch(self): return bool(self.scratch)
    def is_dirty(self): return self.dirty
    def assign_syntax(self, s): self.syntax = s
    def retarget(self, p):
        self.retargets.append(p)
        self._file = p or None
    def is_loading(self): return False
    def em_width(self): return 7.0
    def visible_region(self): return sublime.Region(0, 0)
    def folded_regions(self): return []
    def erase_phantoms(self, k): pass
    def element(self): return None
    def sheet(self): return None
    def is_auto_complete_visible(self): return False
    def close(self):
        self.valid = False
        if self in self._w._views:
            self._w._views.remove(self)
        return True


class Window:
    window_id = 1
    def __init__(self):
        self._views = []
        sublime._windows.append(self)
    def id(self): return 1
    def views(self, include_transient=False): return list(self._views)
    def active_view(self): return self._views[0] if self._views else None
    def find_output_panel(self, name): return None
    def create_output_panel(self, name, unlisted=False):
        return View(self, None)
    def project_data(self): return None
    def settings(self): return sublime._Settings()
    def active_panel(self): return None
    def focus_view(self, v): pass
    def run_command(self, *a): pass
    def show_input_panel(self, *a): return View(self, None)
    def show_quick_panel(self, *a, **k): pass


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
WIN._views += [TAB1, TAB2]
TABS = [TAB1, TAB2]
sublime.View = lambda vid: VIEWS[vid]
sublime.Window = lambda wid: WIN
sublime._buffers = lambda: []

FAILED = []


def say(label, value):
    print("%-66s %s" % (label, value))


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILED.append(label)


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
    sublime.drain()


def off():
    sublime_plugin.unload_plugin(PKG + ".boot")
    sublime.drain()


def sha(path):
    with open(path, "rb") as f:
        data = f.read()
    return "%d bytes %s %r" % (len(data), hashlib.sha256(data).hexdigest()[:12],
                               data[:5])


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
sublime_plugin.reload_plugin(PKG + ".boot")      # the one top-level .py
sublime_plugin.on_api_ready()
check("start: both tabs get a Viewer", settle(loaded))
check("start: one guard listener, from core",
      listeners() == [PKG + ".core.pdfpane"], listeners())
GEN0 = core_ids()
OLD_CORE = live()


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
    V.VIEWERS[locked.id()] = types.SimpleNamespace(locked=True,
                                                   close=lambda: None)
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

elif ROUTE in ("upgrade", "upgrade-nopurge"):
    if ROUTE == "upgrade-nopurge":           # the control: no purge at all
        boot()._forget_generation = lambda package: None
        plant("boot.py", """        for name in _core_modules():
            sys.modules.pop(name, None)
        core = importlib.import_module(CORE)""",
              """        core = importlib.import_module(CORE)""")
    off()                                    # Package Control disables
    # the new version: a changed module, a new module, a module gone
    plant("core/viewer.py", "_package = sys.modules[__package__]",
          "_package = sys.modules[__package__]\nUPGRADED = 2")
    with open(os.path.join(TREE, "core", "newmod.py"), "w") as f:
        f.write("NEW = True\n")
    plant("core/__init__.py", "from . import selfcheck",
          "from . import selfcheck\nfrom . import newmod")
    reload_boot()                            # ... and enables
    check("upgraded: the new code runs",
          getattr(live().viewer, "UPGRADED", None) == 2
          and getattr(getattr(live(), "newmod", None), "NEW", False))
    check("upgraded: rebuilt", settle(loaded))
    check("upgraded: no module of the old version in sys.modules",
          not (set(core_ids().values()) & set(GEN0.values())))
    check("upgraded: one guard listener, the new class",
          listeners() == [PKG + ".core.pdfpane"]
          and sys.modules[PKG + ".core.pdfpane"] is live().pdfpane)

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

elif ROUTE == "j8":
    # J-8: pdfpane's plugin_unloaded clears its OWN generation's self-check
    # phantoms, even while another generation stands in sys.modules (a
    # trial import's stage does, from step 4; staged here by hand, as
    # boot's trial does it: the live modules popped, a fresh import).
    OLD_CORE.selfcheck._keep.append("an old phantom set")
    live_modules = {n: m for n, m in sys.modules.items()
                    if n == PKG + ".core" or n.startswith(PKG + ".core.")}
    for name in live_modules:
        sys.modules.pop(name)
    import importlib
    staged = importlib.import_module(PKG + ".core")
    staged.selfcheck._keep.append("a staged phantom set")
    edit_boot("an edit")
    reload_boot()                            # R-boot'
    check("the old generation's own selfcheck forgot its phantoms",
          OLD_CORE.selfcheck._keep == [], OLD_CORE.selfcheck._keep)
    check("and the other generation's were not its to forget",
          staged.selfcheck._keep == ["a staged phantom set"],
          staged.selfcheck._keep)
    check("then a fresh generation runs, rebuilt",
          new_generation() and live() is not staged and settle(loaded))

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
          "(no zombies)", listeners() == [] and command_classes() == [],
          (listeners(), sorted(c.__name__ for c in command_classes())[:5]))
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
    # A command class in a core module other than pdfpane, printing and
    # selfcheck is registered (attack scope S-3), and one gone from core/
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
    # L-8: an import of core/ that goes no further (a broken sibling, at
    # boot's top level: no core) leaves no effect behind -- no thread, no
    # atexit, no settings callback, no timer, no listener. Measured from an
    # off, where no generation is live.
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
    plant("core/viewport.py", "\nSET_MS = 0\n",
          "\nSET_MS = 0\nthis is not python\n")
    off()
    settle(lambda: False, 1)

    def effects():
        return (threading.active_count(), atexit._ncallbacks(),
                counts["on_change"], len(sublime._pending),
                len(sublime._delayed),
                sum(len(v) for v in sublime_plugin.all_callbacks.values()),
                len(command_classes()))
    before = effects()
    del STATUS[:]
    reload_boot()                           # the on: core does not import
    after = effects()
    check("the import failed: no core", live() is None
          and any("did not import" in m for m in STATUS), STATUS[-1:])
    check("it left no effect behind (threads, atexit, settings callbacks, "
          "timers, listeners, commands)", before == after, (before, after))

gc.collect()
print("")
print("%d FAILED" % len(FAILED) if FAILED else "ALL PASS")
sys.stdout.flush()
os._exit(1 if FAILED else 0)

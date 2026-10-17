"""Sublime's plugin loader, and what survives it: viewer.py's password prompt.

Sublime imports every top-level .py of the package as a plugin, one
`reload_plugin(name)` per file, in alphabetical order (the 4213 console:
"reloading plugin PdfPane.decoys", "... PdfPane.findui", ... "PdfPane.pdfpane",
... "PdfPane.viewer"). reload_plugin, as shipped in 4213's
Lib/python314/sublime_plugin.py (lines 309-318), is

    if m := sys.modules.get(modulename, None):
        unload_module(m)
        m = importlib.reload(m)
    else:
        m = importlib.import_module(modulename)

so a module another plugin already imported is RE-EXECUTED in place: findui
imports viewer, pdfpane imports viewer, and viewer's own turn comes last of
the three and runs its top level a second time over the same module object.
Before 2026-10-17 pdfpane.py assigned its prompt_password into viewer at its
import, and that second run's `prompt_password = None` erased it in every
session (rig F-HOOK, 4213): _open_failed's prompt never asked.

`load()` below is that loop, with the real importlib; unload_module and
load_module are left out (they register commands and listeners, which
nothing here reads), and so is plugin_loaded. The order is the one Sublime
used, not one sublime_plugin.py chooses: sublime_text.exe calls
reload_plugin per file, and the console lines are the measurement.

Each scenario is followed by the same check, through the shipped
_open_failed of the viewer module the commands use -- pdfpane's `V`, which
after a disable and enable is not the one in sys.modules (see unload_all) --
with a tab whose document turned out locked: the prompt branch runs (its
"needs a password" line, and pdfpane's prompt_password queues the one-shot
reopen, unlockable=False) rather than the "could not open" one. The fake
viewer is the one attribute _open_failed reads (`locked`); the views and
the window are plain fakes.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 loader_probe.py
"""
import contextlib
import importlib
import io
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime

PKG = "PdfPane"
REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     PKG))
FAIL = []


def check(label, ok, detail=""):
    print("%-62s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def plugin_modules():
    """Every top-level .py of the package, as Sublime lists them."""
    return sorted("%s.%s" % (PKG, name[:-3]) for name in os.listdir(REPO)
                  if name.endswith(".py"))


def reload_plugin(modulename):
    """sublime_plugin.reload_plugin's import half (4213, lines 309-318)."""
    m = sys.modules.get(modulename, None)
    if m:
        importlib.reload(m)
    else:
        importlib.import_module(modulename)


def load(names):
    for name in names:
        reload_plugin(name)


def unload_all():
    """A package disabled: 4213's unload_plugin (lines 300-304) pops every
    module of it from sys.modules and nothing else. The package object
    PdfPane stays, with its submodule attributes, so at the enable that
    follows `from . import viewer` in findui and pdfpane is answered by the
    attribute -- the PRE-disable viewer, not re-run -- and viewer's own turn
    imports a second viewer module that no command uses. Whether Sublime or
    Package Control's upgrade also clears the package object is for the rig
    (review F2/F3); this models the loader's code only."""
    for name in [n for n in sys.modules if n.startswith(PKG + ".")]:
        sys.modules.pop(name)


class FakeView:
    def __init__(self, view_id):
        self._id = view_id
        self._settings = sublime._Settings()
        self.closed = False
    def id(self): return self._id
    def is_valid(self): return not self.closed
    def window(self): return WINDOW
    def settings(self): return self._settings
    def set_scratch(self, flag): pass
    def close(self): self.closed = True


WINDOW = types.SimpleNamespace(id=lambda: 1)
_next_view = [100]


def prompt_asks(scenario):
    """The shipped _open_failed, for a tab whose document turned out locked."""
    V = sys.modules[PKG + ".pdfpane"].V          # the viewer commands use
    _next_view[0] += 1
    view = FakeView(_next_view[0])
    V.VIEWERS[view.id()] = types.SimpleNamespace(locked=True)
    # Nothing on disk: unlock() sees no /Encrypt and proceeds straight to
    # V.open_pdf, whose reopen is one set_timeout -- not drained here.
    path = os.path.join(REPO, "no-such-dir", "locked.pdf")
    del sublime._pending[:]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        V._open_failed(view, path, "is encrypted and needs a password")
    said = out.getvalue()
    reopens = [fn for fn in sublime._pending
               if fn.__qualname__ == "open_pdf.<locals>.<lambda>"]
    del sublime._pending[:]
    check("%s: _open_failed asks for the password" % scenario,
          "needs a password" in said and "could not open" not in said,
          repr(said.strip().splitlines()[:1]))
    # prompt_password -> open_at(unlockable=False) -> V.open_pdf, whose
    # lambda carries the one-shot: proof the reopen is pdfpane's.
    one_shot = [dict(zip(fn.__code__.co_freevars,
                         (c.cell_contents for c in fn.__closure__)))
                .get("unlockable") for fn in reopens]
    check("%s: and pdfpane's prompt queues the one-shot reopen" % scenario,
          one_shot == [False], "unlockable per reopen: %r" % (one_shot,))


names = plugin_modules()
check("the package lists viewer.py after pdfpane.py",
      names.index(PKG + ".pdfpane") < names.index(PKG + ".viewer"),
      ", ".join(n.split(".")[1] for n in names))

load(names)
prompt_asks("a start (every module, in Sublime's order)")

load([PKG + ".viewer"])
prompt_asks("viewer.py saved alone")

load([PKG + ".pdfpane"])
prompt_asks("pdfpane.py saved alone")

load(names)
prompt_asks("the whole package again, in place")

unload_all()
load(names)
print("  (after the enable, pdfpane.V is sys.modules' viewer: %s)"
      % (sys.modules[PKG + ".pdfpane"].V is sys.modules[PKG + ".viewer"]))
prompt_asks("disabled and enabled (package object kept)")

load(list(reversed(names)))
prompt_asks("every module, in the reverse order")

print("")
print("%d FAILED" % len(FAIL) if FAIL else "ALL PASS")
sys.exit(1 if FAIL else 0)

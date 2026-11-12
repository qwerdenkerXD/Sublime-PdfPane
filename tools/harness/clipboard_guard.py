"""The real clipboard tools never run from a test (copy-image review 6's C4).

Under WSLg the real xclip and wl-copy reach his Windows clipboard, and on
this machine clipboard.route() is a real route (DISPLAY is set and xclip is
installed). So a test that forgot to put its fakes first on the PATH would
copy into his clipboard. install() makes that impossible: every tool start
through renderer._Started -- the one core, the only place core/ starts a
process (killable rule 6, pinned by test_wiring) -- whose argv names xclip,
wl-copy or osascript is refused, loudly, unless the file that name resolves
to is one of the tests' fakes, which carry FAKE_MARK. A name that resolves
to nothing is let through: nothing can run, and the shell says so. A name
is resolved by walking the PATH here, never by shutil.which, which a test
may patch (review 7's (2)).

tests/run.py installs it for the suite (tests/clipboard_guard_arm.py),
test_clipboard.py for itself when it is run directly,
tools/harness/sublime.py for every probe, and a test's child host itself. It patches the renderer
module as it is imported, and again at a reload, by its name -- `renderer`
(the suite imports core/ bare) or `<package>.core.renderer` (the harness).
"""
import importlib.abc
import importlib.machinery
import os
import sys

#: The names of the clipboard tools a route runs.
TOOLS = ("xclip", "wl-copy", "osascript")
#: What every fake carries in its first 4 KiB.
FAKE_MARK = b"PdfPane test fake: never the real tool"


class ToolRefused(RuntimeError):
    """A test was about to run a real clipboard tool."""


def resolve(name, environ=None):
    """The file `name` would run: itself when it is a path, else the first
    executable of that name on the PATH; None when there is none."""
    if os.sep in name:
        return name if os.path.isfile(name) else None
    path = (environ or os.environ).get("PATH", os.defpath)
    for folder in path.split(os.pathsep):
        found = os.path.join(folder or os.curdir, name)
        if os.path.isfile(found) and os.access(found, os.X_OK):
            return found
    return None


def check(argv, environ=None):
    """Raise ToolRefused if `argv` would run a real clipboard tool."""
    for arg in argv:
        if not isinstance(arg, str) or os.path.basename(arg) not in TOOLS:
            continue
        found = resolve(arg, environ)
        if found is None:
            continue
        try:
            with open(found, "rb") as f:
                head = f.read(4096)
        except OSError:
            head = b""
        if FAKE_MARK not in head:
            raise ToolRefused(
                "PdfPane tests: refusing to run %s (%s): it is not one of "
                "the tests' fakes, and the real one reaches his clipboard"
                % (arg, found))


def guard(module):
    """Wrap `module._Started` (a renderer module) once."""
    started = getattr(module, "_Started", None)
    if started is None or getattr(started.__init__, "guarded", False):
        return
    real = started.__init__

    def __init__(self, argv, *args, **kwargs):
        check(argv)
        real(self, argv, *args, **kwargs)
    __init__.guarded = True
    started.__init__ = __init__


def guarded(module):
    started = getattr(module, "_Started", None)
    return started is not None and getattr(started.__init__, "guarded",
                                           False)


def _is_renderer(name):
    return name == "renderer" or name.endswith(".core.renderer")


class _Loader(importlib.abc.Loader):
    def __init__(self, real):
        self.real = real

    def create_module(self, spec):
        return self.real.create_module(spec)

    def exec_module(self, module):
        self.real.exec_module(module)
        guard(module)


class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if not _is_renderer(name):
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path, target)
        if spec is None or spec.loader is None:
            return spec
        spec.loader = _Loader(spec.loader)
        return spec


def install():
    """Guard every renderer module, imported now or later."""
    if not any(isinstance(f, _Finder) for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder())
    for name, module in list(sys.modules.items()):
        if module is not None and _is_renderer(name):
            guard(module)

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
tools/harness/sublime.py for every probe, and a test's child host itself.

It knows the renderer by its file, never by a module's name (review 8's
F5): every module the source loader runs -- an import, a reload, a
package imported as `core`, a file loaded under a name of its own -- is
guarded when its file IS renderer.py, by (device, inode), where this
guard finds it: beside the repo's tools/harness (the suite), or in a
probe's folder through its PdfPane link (the harness).
"""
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


_HERE = os.path.dirname(os.path.abspath(__file__))
#: Where renderer.py is, seen from this file: the repo (tools/harness/..)
#: and a probe's folder (its PdfPane link, boot_probe's copy).
_RENDERERS = (os.path.join(_HERE, os.pardir, os.pardir, "core", "renderer.py"),
              os.path.join(_HERE, "PdfPane", "core", "renderer.py"))


def _identity(path):
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return None
    return st.st_dev, st.st_ino


def is_renderer(module):
    """Is `module` renderer.py, whatever it is called?"""
    found = _identity(getattr(module, "__file__", None))
    return found is not None and found in {
        _identity(path) for path in _RENDERERS} - {None}


_REAL_EXEC = []


def _exec_module(loader, module):
    _REAL_EXEC[0](loader, module)
    if is_renderer(module):
        guard(module)


def install():
    """Guard every renderer module, loaded now or later, by its file."""
    if not _REAL_EXEC:
        _REAL_EXEC.append(importlib.machinery.SourceFileLoader.exec_module)
        importlib.machinery.SourceFileLoader.exec_module = _exec_module
    for module in list(sys.modules.values()):
        if module is not None and is_renderer(module):
            guard(module)

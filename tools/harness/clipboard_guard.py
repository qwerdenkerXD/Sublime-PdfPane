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

The same wrapper refuses a login shell (xplat-fix part 2, section 0S 4):
no test ever runs his real login shell, which would read his own profile.
Any start whose argv[1:3] is ["-l", "-c"] -- the shape of a login shell's
run (core/ starts none since part 2's §L.A; the guard stays so that no
revert, fake or future code runs his profile) -- raises ShellGuardRefused,
which is not an OSError (so a caller's `except OSError` can never take it
for a launch error), unless argv[0]'s file name carries FAKE_SHELL_MARK: a
test's own fake shell. Every refusal is kept in SHELL_REFUSED too, so a row
can tell that none was swallowed on its way.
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


#: What a test's fake login shell carries in its file name.
FAKE_SHELL_MARK = "pdfpane-fake-shell"
#: Every login-shell argv refused, in order (a row asserts it stayed empty).
SHELL_REFUSED = []


class ShellGuardRefused(RuntimeError):
    """A test was about to run a real login shell. Not an OSError: no
    `except OSError` in core/ can take it for a launch error."""


def check_shell(argv):
    """Raise ShellGuardRefused if `argv` is a login shell's run (argv[1:3]
    ["-l", "-c"]) whose argv[0] is not a test's fake shell."""
    if len(argv) < 3 or list(argv[1:3]) != ["-l", "-c"]:
        return
    if FAKE_SHELL_MARK in os.path.basename(str(argv[0])):
        return
    SHELL_REFUSED.append(list(argv))
    raise ShellGuardRefused(
        "PdfPane tests: refusing to run a login shell (%r): no test runs "
        "his real login shell; a fake one carries %r in its file name"
        % (list(argv[:3]), FAKE_SHELL_MARK))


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
    """Raise ShellGuardRefused if `argv` is a real login shell's run
    (check_shell), and ToolRefused if it would run a real clipboard
    tool."""
    check_shell(argv)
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

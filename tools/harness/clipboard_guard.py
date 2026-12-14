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
core/ starts none since part 2's §L.A. The guard is a name check, not a
barrier: it catches the common spellings below and no others. Refused,
with ShellGuardRefused:
  * an argv element whose file name is a shell's (is_shell: sh, bash, zsh,
    dash, ksh, ksh93, mksh, oksh, pdksh, yash, ash, posh, fish, csh, tcsh;
    a version, a .exe or a leading "-" allowed), anywhere in the argv
    (`wsl.exe -e bash -lc ...`, `env zsh -l`), when its name starts with
    "-" or the option words it reads before its first operand hold one of
    these, each as an argv word of its own: `--login`, a single-dash
    cluster holding l (`-l`, `-lc`, `-il`, `-l -i -c`, `-c -l`), or
    `-o login` (any case, underscores ignored);
  * any argv whose argv[1:3] is ["-l", "-c"] (master's login-shell run),
    whatever argv[0] is named.
Not caught (measured by the review of xplat-rest, round 2): zsh's
`+o nologin` and `--LOGIN` or `--log_in`; bash's `-O extglob -l` and
`--rcfile F -l` (`--init-file` likewise: the scan stops at the value); a
login shell inside a `-c` string (`sh -c 'bash -l -c ...'`, `bash -c
'exec -l bash'`, `sh -c 'exec "$0" -l -c "$1"' zsh ...`); a shell under
another name (a symlink `mysh -lc`, `rbash -l`); and by design su -l,
sudo -i, `script -qc 'bash -l'`, `env -S 'zsh -l'`, a Python os.system,
and `wsl.exe -d D` with no command or `--shell-type login`. The check
that catches a native lookup coming back, in whatever spelling, is
test_renderer's LA-none and LA-synctex-none: they record every _Started
argv of the macOS search and fail if any names a shell at all.
(The coordinator's call, under his rule "Don't overcomplicate things if
there is working machinery that covers the case.")
ShellGuardRefused is not an OSError (so a caller's `except OSError` can
never take it for a launch error). A file name carrying FAKE_SHELL_MARK is
a test's own fake shell, and is let through. Every refusal is kept in
SHELL_REFUSED too, so a row can tell that none was swallowed on its way.
"""
import importlib.machinery
import os
import re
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


#: A shell's file name: a POSIX, fish or csh-family shell, a version or a
#: Windows .exe allowed, a leading "-" (a login shell's argv[0]) too.
_SHELL_NAME = re.compile(
    r"-?(sh|bash|zsh|dash|ksh|ksh93|mksh|oksh|pdksh|yash|ash|posh|fish|csh"
    r"|tcsh)([-.]?\d[\d.]*)?(\.exe)?$", re.IGNORECASE)


def is_shell(arg):
    """Whether `arg` (an argv element) names a shell by its file name."""
    return isinstance(arg, str) and bool(
        _SHELL_NAME.match(os.path.basename(arg.replace("\\", "/"))))


def _logs_in(options):
    """Whether a shell's leading option words hold one of the login flags
    this guard knows: --login, a single-dash cluster holding l (-l, -lc,
    -il), or -o login (any case, underscores ignored). Not every spelling:
    see the module docstring."""
    for i, word in enumerate(options):
        if word == "--login":
            return True
        if word in ("-o", "+o"):
            value = options[i + 1] if i + 1 < len(options) else ""
            if word == "-o" and value.replace("_", "").lower() == "login":
                return True
            continue
        if word.startswith("-") and not word.startswith("--") \
                and "l" in word[1:]:
            return True
    return False


def _leading_options(args):
    """The words a shell reads as options before its first operand (`-o`
    and `+o` take the next word as their value)."""
    options, taking = [], False
    for arg in args:
        if taking:
            options.append(str(arg))
            taking = False
            continue
        if not isinstance(arg, str) or arg in ("-", "--") \
                or arg[:1] not in ("-", "+"):
            break
        options.append(arg)
        taking = arg in ("-o", "+o")
    return options


def login_shell(argv):
    """The argv element of `argv` that starts a login shell (see the module
    docstring), or None; a test's fake shell (FAKE_SHELL_MARK) is none."""
    argv = list(argv)
    for i, arg in enumerate(argv):
        if not is_shell(arg) or FAKE_SHELL_MARK in os.path.basename(arg):
            continue
        if os.path.basename(arg.replace("\\", "/")).startswith("-") \
                or _logs_in(_leading_options(argv[i + 1:])):
            return arg
    if len(argv) >= 3 and argv[1:3] == ["-l", "-c"] \
            and FAKE_SHELL_MARK not in os.path.basename(str(argv[0])):
        return argv[0]
    return None


def check_shell(argv):
    """Raise ShellGuardRefused if `argv` starts a login shell (login_shell)
    that is not a test's fake one."""
    shell = login_shell(argv)
    if shell is None:
        return
    SHELL_REFUSED.append(list(argv))
    raise ShellGuardRefused(
        "PdfPane tests: refusing to run a login shell (%r in %r): no test "
        "runs his real login shell; a fake one carries %r in its file name"
        % (shell, list(argv[:4]), FAKE_SHELL_MARK))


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

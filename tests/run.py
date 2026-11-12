"""Headless test runner for PdfPane.

    python3 tests/run.py                 everything
    python3 tests/run.py renderer        only test_renderer.py
    python3 tests/run.py -q              quiet

    PDFPANE_TEST_BACKENDS=mupdf   python3 tests/run.py
    PDFPANE_TEST_BACKENDS=poppler python3 tests/run.py

The last two force one backend at a time, which is the plan's verification
step and the only way to exercise the skip path on a machine that has both.

No Sublime, no third-party packages: layout.py and renderer.py are both
importable on their own, and this file refuses to run if that ever stops
being true. The renderer tests spawn mutool and pdftoppm against the
fixtures, so this is an integration suite as much as a unit one -- the
failures it exists to catch (an inherited page box, a rotated page, a
truncated file) only appear once a real tool has read a real PDF.

Skipped tests are never silent: whatever was skipped, and why, is printed
before the exit code.
"""

import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# The modules live in core/ (boot.py is the package's only top-level .py), and
# the pure ones are imported bare from there.
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, HERE)


def _guard_the_clipboard():
    """The real xclip, wl-copy or osascript never run from the suite: under
    WSLg they reach his Windows clipboard, and here route() is a real route
    (tools/harness/clipboard_guard.py, review 6's C4). Loaded by its path:
    tools/harness holds a `sublime` the suite must not import."""
    import importlib.util
    path = os.path.join(ROOT, "tools", "harness", "clipboard_guard.py")
    spec = importlib.util.spec_from_file_location("clipboard_guard", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules["clipboard_guard"] = module
    module.install()


_guard_the_clipboard()

# The two modules that must stay importable outside the plugin host. A
# `import sublime` in either one turns the whole suite into an ImportError
# traceback, which is a much worse message than the one below.
PURE_MODULES = ["core/renderer.py", "core/layout.py", "core/pdftext.py",
                "core/overlay.py", "core/synctex.py", "core/decoys.py",
                "core/scheme.py", "core/viewport.py", "core/printout.py",
                "core/savenet.py", "core/declined.py", "core/pictures.py",
                "core/clipboard.py"]

RULE = "=" * 72

# Every module of the package, including the four the test suite can never
# import because they need the plugin host. Those four are 14,000 lines
# that nothing else checks even for a typo -- and a NameError in one of them
# is not a failing test, it is a dead thread in someone's editor with a
# traceback in a console they are not looking at. test_wiring.py holds this
# list to every module there is.
ALL_MODULES = ["boot.py", "core/__init__.py", "core/clipboard.py",
               "core/declined.py",
               "core/decoys.py",
               "core/findui.py", "core/host.py", "core/layout.py",
               "core/overlay.py", "core/pdfpane.py", "core/pdftext.py",
               "core/pictures.py", "core/printing.py", "core/printout.py", "core/renderer.py",
               "core/savenet.py", "core/scheme.py", "core/selfcheck.py",
               "core/synctex.py", "core/viewer.py", "core/viewport.py"]


def lint():
    """pyflakes over the whole package, if it is installed.

    Optional on purpose -- the suite has no third-party dependencies and is
    not going to grow one -- but loud when it is skipped, because this is the
    only check that reads the modules the tests cannot import.

    It exists because of a one-word bug that shipped: viewer.py called
    wsl_distro() without importing it. Every test passed; the headless probe
    passed too, because it runs where find_tool() reports "native" and the
    call sits behind `mode == "wsl"`. On Windows it was a NameError on a
    worker thread, which killed SyncTeX for the whole session and reported
    nothing anywhere a user would look.
    """
    try:
        from pyflakes.api import checkPath
        from pyflakes.reporter import Reporter
    except ImportError:
        print(RULE)
        print("pyflakes is not installed, so the modules that need Sublime")
        print("(viewer.py, pdfpane.py, selfcheck.py, findui.py) were not")
        print("checked at all.")
        print("  pip install pyflakes")
        print(RULE)
        print("")
        return True

    import io
    out, err = io.StringIO(), io.StringIO()
    reporter = Reporter(out, err)
    problems = sum(checkPath(os.path.join(ROOT, name), reporter)
                   for name in ALL_MODULES)
    if not problems:
        return True
    print(RULE)
    print("pyflakes found %d problem(s):" % problems)
    for line in (out.getvalue() + err.getvalue()).splitlines():
        print("  %s" % line.replace(ROOT + os.sep, ""))
    print("")
    print("An undefined name here is not a style question: viewer.py and")
    print("pdfpane.py are never imported by this suite, so this is the only")
    print("thing standing between a typo and a dead thread in the editor.")
    print(RULE)
    return False


def sublime_imports(path):
    """Every 'sublime' import in `path`, by line number."""
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    hits = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            if name == "sublime" or name.startswith("sublime."):
                hits.append((node.lineno, name))
    return hits


def check_purity():
    """Refuse to run if a pure module grew a Sublime dependency."""
    broken = []
    for name in PURE_MODULES:
        path = os.path.join(ROOT, name)
        if not os.path.isfile(path):
            broken.append((name, [(0, "file is missing")]))
            continue
        hits = sublime_imports(path)
        if hits:
            broken.append((name, hits))
    if not broken:
        return True

    print(RULE)
    print("BROKEN: a module that must stay headless now imports sublime.")
    for name, hits in broken:
        for lineno, what in hits:
            print("  %s:%d  %s" % (name, lineno, what))
    print("")
    print("renderer.py and layout.py hold the logic that can actually be")
    print("wrong, and they are testable only because they are pure. Move")
    print("the sublime-dependent code into pdfpane.py or viewer.py.")
    print(RULE)
    return False


def report_environment():
    """Print which backends the renderer tests will really exercise."""
    import test_renderer as tr

    print(RULE)
    print("PdfPane headless tests")
    print("  python    %s" % sys.version.split()[0])
    print("  platform  %s" % sys.platform)
    for label, backend, why in (("mupdf  ", tr.MUPDF, tr.MUPDF_WHY),
                                ("poppler", tr.POPPLER, tr.POPPLER_WHY)):
        if backend is None:
            print("  %s   NOT AVAILABLE -- %s" % (label, why))
        else:
            versions = ", ".join(sorted(t.version
                                        for t in backend.tools.values()))
            print("  %s   %s (%s)" % (label, versions, backend.mode))
    print(RULE)
    print("")
    return tr.BACKENDS


def report_skips(result):
    if not result.skipped:
        return
    by_reason = {}
    for test, reason in result.skipped:
        by_reason.setdefault(reason, []).append(str(test))
    print("")
    print(RULE)
    print("SKIPPED %d test(s):" % len(result.skipped))
    for reason in sorted(by_reason):
        print("  %s" % reason)
        for name in sorted(by_reason[reason]):
            print("      %s" % name)
    print(RULE)


def main(argv):
    if not check_purity():
        return 2
    if not lint():
        return 4

    verbosity = 1 if "-q" in argv else 2
    wanted = [a for a in argv if not a.startswith("-")]

    backends = report_environment()

    loader = unittest.TestLoader()
    suite = loader.discover(HERE, pattern="test_*.py", top_level_dir=HERE)
    if wanted:
        keep = unittest.TestSuite()
        for test in iter_tests(suite):
            if any(w in test.id() for w in wanted):
                keep.addTest(test)
        suite = keep

    # Everything on one stream, or the banner and the per-test lines
    # interleave unpredictably as soon as the output is piped.
    runner = unittest.TextTestRunner(verbosity=verbosity, stream=sys.stdout)
    result = runner.run(suite)
    report_skips(result)

    if not backends:
        # Everything that touches a PDF was skipped, so a green run here
        # would mean nothing at all.
        print("")
        print(RULE)
        print("FAIL: no PDF backend was found, so nothing was verified")
        print("      against a real document. Install mupdf-tools or")
        print("      poppler-utils and run this again.")
        print(RULE)
        return 3

    return 0 if result.wasSuccessful() else 1


def iter_tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            for test in iter_tests(item):
                yield test
        else:
            yield item


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

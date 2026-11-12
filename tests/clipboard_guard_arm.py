"""Arms tools/harness/clipboard_guard.py in a test process (review 6's C4,
review 7's (2)): the real xclip, wl-copy or osascript never run from a test
-- under WSLg they reach his Windows clipboard, and on this machine route()
is a real route. tests/run.py arms it for the suite; a test module that can
reach a clipboard route arms it itself, so that running that module
directly (python3 tests/test_clipboard.py) is guarded too.

The guard is loaded by its path, as the module `clipboard_guard`:
tools/harness also holds a `sublime` the suite must not import."""

import importlib.util
import os
import sys

GUARD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "tools", "harness", "clipboard_guard.py")


def arm():
    """The guard, loaded once and installed (again: install() is idempotent).
    Returns the module."""
    module = sys.modules.get("clipboard_guard")
    if module is None:
        spec = importlib.util.spec_from_file_location("clipboard_guard",
                                                      GUARD)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["clipboard_guard"] = module
    module.install()
    return module

"""on_platform: the suite's twin of tools/harness/sublime.py's helper. The
suite never imports sublime (run.py), so only sys.platform is set; every
platform read this fakes -- renderer.native_place(), the search wording,
keys.name() -- reads it at call time."""

import contextlib
import sys


@contextlib.contextmanager
def on_platform(name):
    """sys.platform as `name` ("win32", "darwin", "linux") inside."""
    real = sys.platform
    sys.platform = name
    try:
        yield
    finally:
        sys.platform = real

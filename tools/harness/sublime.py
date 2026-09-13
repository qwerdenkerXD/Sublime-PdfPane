import fnmatch
import os
import tempfile

LAYOUT_BLOCK = 2
LAYOUT_INLINE = 0
# Popup flags, same values as the real module: a stub that is missing a
# constant turns a working call into an AttributeError, and a caller that
# guards its API calls swallows it -- which is how the annotation popup
# came back "0 popups" while the code was right.
COOPERATE_WITH_AUTO_COMPLETE = 2
HIDE_ON_MOUSE_MOVE = 4
HIDE_ON_MOUSE_MOVE_AWAY = 8
KEEP_ON_SELECTION_MODIFIED = 16
HIDE_ON_CHARACTER_EVENT = 32
OP_EQUAL = 0
OP_NOT_EQUAL = 1
_pending = []
_delayed = []
# A delay is kept out of the ordinary queue rather than ignored: code that
# schedules something for *later* (a flash that clears itself, the poll
# heartbeat) would otherwise have it run on the next drain, and a probe would
# see the state after the timer instead of the state the user sees.
def set_timeout(fn, delay=0):
    (_pending if not delay else _delayed).append(fn)
def set_timeout_async(fn, delay=0):
    (_pending if not delay else _delayed).append(fn)
def drain(limit=200):
    n = 0
    while _pending and n < limit:
        _pending.pop(0)()
        n += 1
    return n
def drain_delayed(limit=200):
    """Run what was scheduled with a delay, as if the timers had fired."""
    n = 0
    while _delayed and n < limit:
        _delayed.pop(0)()
        n += 1
    return n
def status_message(msg): pass
# The clipboard, kept rather than discarded, because a probe's only way to
# see that a copy happened is to read back what was put there. Missing
# entirely until 2026-08-28, which would have turned every copy into an
# AttributeError on a worker thread -- the exact failure the note at the
# top of this file describes.
_clipboard = [""]
def set_clipboard(text): _clipboard[0] = text
def get_clipboard(size_limit=16777216): return _clipboard[0]
def ok_cancel_dialog(msg, ok_title="", title=""): return True
def message_dialog(msg): pass
def find_resources(pattern):
    """What Sublime's resource index would answer, from the real files.

    Real, not a canned string: viewer.page_syntax() picks the copy whose
    path names its own package, and a stub that returned one hardcoded
    entry would make that choice untestable -- and a stub that raised (this
    was missing until 2026-09-07) would send every probe down the Plain
    Text fallback while the shipped path went unexercised. So it globs the
    package the harness symlinked in, exactly as the editor does.
    """
    root = os.path.dirname(os.path.abspath(__file__))
    found = []
    for pkg in sorted(os.listdir(root)):
        # The harness lays a run out the way Sublime lays out Packages/:
        # the stubs at the top, and the package itself symlinked in beside
        # them as a directory. So every subdirectory here is a package --
        # but User, which is what the index below answers for.
        inside = os.path.join(root, pkg)
        if pkg == "User" or not os.path.isdir(inside):
            continue
        try:
            names = sorted(os.listdir(inside))
        except OSError:
            continue
        found.extend("Packages/%s/%s" % (pkg, name) for name in names
                     if fnmatch.fnmatch(name, pattern))
    found.extend(path for path in _indexed
                 if fnmatch.fnmatch(path.rsplit("/", 1)[1], pattern))
    return found
# Packages/, where a probe says it is. By default the harness directory,
# which is laid out like it; scheme_probe.py points it at a path with a
# space, so a folder spelled out instead of asked for shows as a file in
# the wrong place.
_packages = [os.path.dirname(os.path.abspath(__file__))]
def packages_path(): return _packages[0]
# What Sublime's resource index has seen under packages_path()/User, as of
# the last index_resources(). The editor lists a NEW file about 470 ms after
# it is written (docs/PLAN.md, step 0, item 23) and logs "Unable to find"
# for one applied before that (item 22). A stub that listed it at once would
# let code that applies too early pass, so it is listed only when a probe
# says the scan has caught up.
_indexed = []
def index_resources():
    """Sublime's resource scan catching up with the disk."""
    root = packages_path()
    found = []
    for folder, _dirs, names in os.walk(os.path.join(root, "User")):
        inside = os.path.relpath(folder, root).replace(os.sep, "/")
        found.extend("Packages/%s/%s" % (inside, name)
                     for name in sorted(names))
    _indexed[:] = found
def version(): return "4200"
def platform(): return "linux"
def cache_path(): return os.path.join(tempfile.gettempdir(), "pdfpane-harness")
def arch(): return "x64"
class Region:
    def __init__(self, a, b=None): self.a, self.b = a, b if b is not None else a
    def begin(self): return min(self.a, self.b)
    def end(self): return max(self.a, self.b)
    def empty(self): return self.a == self.b
    def size(self): return abs(self.b - self.a)
class Phantom:
    # region/layout/on_navigate are kept, not just the html: a probe that
    # wants to press a control has to be able to find its href and call the
    # callback the way minihtml would.
    def __init__(self, region, content, layout, on_navigate=None):
        self.region = region
        self.content = content
        self.layout = layout
        self.on_navigate = on_navigate
class PhantomSet:
    def __init__(self, view, key): self.view = view; self.key = key; self.phantoms = []
    def update(self, ph): self.phantoms = ph
class _Settings(dict):
    def get(self, k, d=None): return dict.get(self, k, d)
    def set(self, k, v): self[k] = v
    def erase(self, k): self.pop(k, None)
    def has(self, k): return k in self
    def add_on_change(self, *a): pass
    def clear_on_change(self, *a): pass
# One object per name, as the real API does -- a probe that sets a value has
# to see it again on the next call, and so does the code under test.
_settings = {}
def load_settings(name): return _settings.setdefault(name, _Settings())
ENCODED_POSITION = 1
TRANSIENT = 4
def active_window(): return _windows[0] if _windows else None
# Whatever windows a probe has registered. find_view() looks past the window
# it was given, and the two-viewers-for-one-document case is only reachable
# through this call.
_windows = []
def windows(): return list(_windows)
def error_message(msg): _errors.append(msg)
_errors = []

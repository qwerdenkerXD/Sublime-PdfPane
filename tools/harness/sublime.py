import fnmatch
import os
import tempfile
import time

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
# Region flags, the real module's values (the self-check's minimap probe
# read them at import; probes still may).
HIDE_ON_MINIMAP = 2
DRAW_NO_FILL = 32
# Only the underline drawn (Find All's links, find-all 8.2), as Sublime's
# own values.
DRAW_NO_OUTLINE = 256
DRAW_SOLID_UNDERLINE = 512
# NewFileFlags: a new tab beside the focused sheet, as a selected pair
# (Find All's results tab, find-all 4.5.2).
ADD_TO_SELECTION = 32
_pending = []
_delayed = []
# A delay is kept out of the ordinary queue rather than ignored: code that
# schedules something for *later* (a flash that clears itself, the poll
# heartbeat) would otherwise have it run on the next drain, and a probe would
# see the state after the timer instead of the state the user sees.
#
# A delayed timer is kept as (due, order, fn) on a clock of its own, and they
# fire in the order they come DUE: a 16 ms check queued after a 180 ms one
# fires first, as in the editor. Insertion order made that pair run the
# wrong way round (review of 2026-09-13).
_now = [0]
_order = [0]
def set_timeout(fn, delay=0):
    if not delay:
        _pending.append(fn)
        return
    _order[0] += 1
    _delayed.append((_now[0] + delay, _order[0], fn))
set_timeout_async = set_timeout
def drain(limit=200):
    n = 0
    while _pending and n < limit:
        _pending.pop(0)()
        n += 1
    return n
def advance(limit=1000):
    """Run every timer as the editor's loop would, until none is left: what
    is due now first, then the earliest delayed one, the clock moving to it.
    Unlike drain() + drain_delayed(), a zero-delay timer that a delayed one
    queues runs before the next delayed one (review of 2026-09-13)."""
    n = 0
    while _pending or _delayed:
        if n >= limit:
            # A limit reached with timers still queued is a loop, not a
            # quiet end: said, never truncated (review of 2026-09-13).
            raise RuntimeError("advance() ran %d timers and %d more are "
                               "queued: a loop?" % (n, len(_pending)
                                                    + len(_delayed)))
        if _pending:
            _pending.pop(0)()
        else:
            timer = min(_delayed)
            _delayed.remove(timer)
            _now[0] = max(_now[0], timer[0])
            timer[2]()
        n += 1
    return n
def drain_delayed(limit=200):
    """Run what was scheduled with a delay, as if the timers had fired:
    earliest due first, the clock moving to each. What they queue with no
    delay waits for the next drain()."""
    n = 0
    while _delayed and n < limit:
        timer = min(_delayed)
        _delayed.remove(timer)
        _now[0] = max(_now[0], timer[0])
        timer[2]()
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
# Installed Packages/, where a .sublime-package lives: a real folder, one per
# run, made on first use and removed at exit as cache_path()'s is, unless a
# probe says where it is (boot_probe's zip rows plant PdfPane's zip there).
# Until 2026-12-12 there was none, so nothing could look for a zip install.
_installed = []
def installed_packages_path():
    if not _installed:
        import atexit, shutil
        _installed.append(tempfile.mkdtemp(prefix="pdfpane-installed-"))
        atexit.register(shutil.rmtree, _installed[0], True)
    return _installed[0]
def version(): return "4213"            # the floor (MIN_BUILD)
#: What platform() answers: "linux", unless on_platform says otherwise.
_PLATFORM = ["linux"]
def platform(): return _PLATFORM[0]


import contextlib as _contextlib
import sys as _platform_sys


@_contextlib.contextmanager
def on_platform(name):
    """sys.platform and platform() together, as Sublime on `name` answers
    them: win32 -> "windows", darwin -> "osx", linux -> "linux" (xplat-fix
    part 1, section 0). Every platform read PdfPane makes reads one of the
    two at call time; tests/platforms.py is the suite's twin."""
    real, said = _platform_sys.platform, _PLATFORM[0]
    _platform_sys.platform = name
    _PLATFORM[0] = {"win32": "windows", "darwin": "osx"}.get(name, "linux")
    try:
        yield
    finally:
        _platform_sys.platform, _PLATFORM[0] = real, said
_cache = []
def cache_path():
    """Sublime's cache folder, one per probe run: made on first use and
    removed at exit, so no run reads another's places.json (two at once
    shared one) and none leaves a pdfpane-harness folder in the temp
    folder behind."""
    if not _cache:
        import atexit, shutil
        _cache.append(tempfile.mkdtemp(prefix="pdfpane-harness-"))
        atexit.register(shutil.rmtree, _cache[0], True)
    return _cache[0]
def arch(): return "x64"
import enum
class FindFlags(enum.IntFlag):
    # PdfPane maps decoys.FindCall to these BY NAME (findui._FIND_FLAGS),
    # so a probe depends on the names being there, not on the values.
    NONE = 0
    LITERAL = 1
    IGNORECASE = 2
    WHOLEWORD = 4
    REVERSE = 8
    WRAP = 16
class Fresh:
    """A new handle on a view or a window, as sublime.py hands them out:
    window.views(), active_view() and every listener callback build a fresh
    View for the same id. Equal by id, as the real View is, and never the
    same object -- so code that compares handles with `is` fails here as it
    fails in the editor, where the harness used to hide it (review of
    2026-09-13). Everything else goes through to the object behind it."""

    def __init__(self, target):
        while isinstance(target, Fresh):
            target = object.__getattribute__(target, "_target")
        object.__setattr__(self, "_target", target)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_target"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_target"), name, value)

    def __eq__(self, other):
        return hasattr(other, "id") and other.id() == self.id()

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash(self.id())
def fresh(target):
    """A fresh handle on `target`, or None."""
    return None if target is None else Fresh(target)
class Region:
    def __init__(self, a, b=None): self.a, self.b = a, b if b is not None else a
    def begin(self): return min(self.a, self.b)
    def end(self): return max(self.a, self.b)
    def empty(self): return self.a == self.b
    def size(self): return abs(self.b - self.a)
    def contains(self, x):
        """Sublime's: a point between begin and end, both included, or a
        region inside this one."""
        if isinstance(x, Region):
            return self.begin() <= x.begin() and x.end() <= self.end()
        return self.begin() <= x <= self.end()
# -- phantoms: the BUFFER's ----------------------------------------------------
#
# Sublime's own Phantom and PhantomSet (Lib/python33/sublime.py of ST 4200;
# py314's update is the same diff), over ONE fake of the view's side that
# every probe's view shares (ViewPhantoms): a phantom belongs to the buffer
# (rig "Phantoms across views", 3/3), so an id added through one view is
# found, moved and erased through any view of it, and erase_phantoms(key) is
# buffer-wide (measured). Until 2026-11-23 the stub PhantomSet was a one-line
# no-op with no ids, so a probe could neither see a push's API calls nor run
# code that talks to the view by id (apply_phantoms' trusted path) -- every
# record id was None and every such push would have taken another path.

#: The view-side calls, counted across every view of the run (buffer_view.API
#: is this dict): add_phantom and erase (by id) per call, query_phantoms per
#: id asked, erase_phantoms per call, update per PhantomSet.update, and
#: text_point where a probe's view counts it.
API = {"text_point": 0, "query_phantoms": 0, "add_phantom": 0, "erase": 0,
       "erase_phantoms": 0, "update": 0}
#: How many ids each query_phantoms call asked, in call order (row ap0: a
#: push whose only query asks one id is the trusted path's canary).
QUERIES = []
#: Every Viewer push the harness saw (_patch_viewer_made): "trusted" (no
#: PhantomSet.update, its one query of one id), "full" (PhantomSet.update),
#: "none" (nothing pushed: closed, not ours, or the identical list).
PUSHES = {"trusted": 0, "full": 0, "none": 0}


class Phantom:
    # region/layout/on_navigate are kept, not just the html: a probe that
    # wants to press a control has to be able to find its href and call the
    # callback the way minihtml would. `id` is None until add_phantom has
    # answered, as the real class's.
    def __init__(self, region, content, layout, on_navigate=None):
        self.region = region
        self.content = content
        self.layout = layout
        self.on_navigate = on_navigate
        self.id = None

    def to_tuple(self):
        return ((self.region.a, self.region.b), self.content, self.layout,
                self.on_navigate)


class PhantomSet:
    """Sublime's PhantomSet.update(), its three API calls to the view."""

    def __init__(self, view, key=""):
        self.view = view
        self.key = key
        self.phantoms = []

    def update(self, new_phantoms):
        API["update"] += 1
        new_phantoms = {p.to_tuple(): p for p in new_phantoms}
        # Where the view has moved each phantom to since it was put there:
        # the half of the diff that decides whether a phantom is kept.
        regions = self.view.query_phantoms([p.id for p in self.phantoms])
        for phantom, region in zip(self.phantoms, regions):
            phantom.region = region
        current = {p.to_tuple(): p for p in self.phantoms}
        for key, p in new_phantoms.items():
            try:
                p.id = current[key].id
            except KeyError:
                p.id = self.view.add_phantom(self.key, p.region, p.content,
                                             p.layout, p.on_navigate)
        new_ids = set([p.id for p in new_phantoms.values()])
        for p in self.phantoms:
            if p.id not in new_ids:
                self.view.erase_phantom_by_id(p.id)
        self.phantoms = [p for p in new_phantoms.values()]


class PhantomStore:
    """One buffer's phantoms: `at` id -> point (an edit moves it), `info` id
    -> (key, content, layout, on_navigate)."""

    def __init__(self):
        self.at = {}
        self.info = {}

    def of_key(self, key):
        """[(point, content)] of `key`'s phantoms, sorted."""
        return sorted((self.at[i], info[1]) for i, info in self.info.items()
                      if info[0] == key and i in self.at)


_STORES = {}                    # ("buffer", id) / ("view", id) -> PhantomStore
_phantom_ids = [0]              # one id sequence, as the editor's


def _fake_time(method):
    """Charge the time spent in here to the fake (`fake_seconds`), not to
    the code under test: in the editor these are API calls whose cost the
    harness cannot see."""
    def timed(self, *args, **kwargs):
        start = time.perf_counter()
        try:
            return method(self, *args, **kwargs)
        finally:
            self.fake_seconds = getattr(self, "fake_seconds", 0.0) \
                + time.perf_counter() - start
    timed.__name__ = method.__name__
    return timed


class ViewPhantoms:
    """The view's side of phantoms, shared by every probe's view: the
    buffer's store, found as viewer._buffer_key finds a buffer (its
    buffer_id(), else the view's own id). A view whose buffer is an object
    of its probe (buffer_view.BufferView) overrides phantom_store()."""

    fake_seconds = 0.0

    def __init__(self):
        self.fake_seconds = 0.0

    def phantom_store(self):
        buffer_id = getattr(self, "buffer_id", None)
        key = ("buffer", buffer_id()) if buffer_id is not None \
            else ("view", self.id())
        return _STORES.setdefault(key, PhantomStore())

    @property
    def phantom_at(self):
        """id -> point of every phantom of the buffer (any key)."""
        return self.phantom_store().at

    def text_to_layout(self, point):
        """A view that models no rows answers none laid out: every point at
        0, so nothing can be read off them. Since the drawn window
        (2026-12-02) PdfPane reads the tab's own rows (its chrome, a bare
        line's pitch); buffer_view.BufferView and phantom_layout.PhantomView
        model rows, and override this."""
        return (0.0, 0.0)

    @_fake_time
    def add_phantom(self, key, region, content, layout, on_navigate=None):
        API["add_phantom"] += 1
        store = self.phantom_store()
        _phantom_ids[0] += 1
        phantom_id = _phantom_ids[0]
        store.at[phantom_id] = region.a
        store.info[phantom_id] = (key, content, layout, on_navigate)
        return phantom_id

    @_fake_time
    def query_phantoms(self, ids):
        """A Region per id; an id the buffer does not hold answers (-1, -1),
        as the editor's (erased or never added)."""
        ids = list(ids)
        API["query_phantoms"] += len(ids)
        QUERIES.append(len(ids))
        at = self.phantom_store().at
        return [Region(at.get(i, -1)) for i in ids]

    @_fake_time
    def erase_phantom_by_id(self, phantom_id):
        API["erase"] += 1
        store = self.phantom_store()
        store.at.pop(phantom_id, None)
        store.info.pop(phantom_id, None)

    @_fake_time
    def erase_phantoms(self, key):
        API["erase_phantoms"] += 1
        store = self.phantom_store()
        for phantom_id in [i for i, info in store.info.items()
                           if info[0] == key]:
            store.at.pop(phantom_id, None)
            store.info.pop(phantom_id, None)

    def phantoms_of(self, key="pdfpane"):
        """[(point, content)] of the buffer's phantoms of `key`, sorted."""
        return self.phantom_store().of_key(key)
class _Settings(dict):
    def get(self, k, d=None): return dict.get(self, k, d)
    def set(self, k, v): self[k] = v
    def erase(self, k): self.pop(k, None)
    def has(self, k): return k in self
    def to_dict(self): return dict(self)
    def add_on_change(self, *a): pass
    def clear_on_change(self, *a): pass
# One object per name, as the real API does -- a probe that sets a value has
# to see it again on the next call, and so does the code under test.
_settings = {}
def load_settings(name): return _settings.setdefault(name, _Settings())
#: Every save_settings(name), in order: what a probe checks a write by.
SAVED = []
def save_settings(name): SAVED.append(name)
def decode_value(text):
    """sublime.decode_value as far as a settings file needs, as measured on
    4215 (hue rev4, L7): a BOM, an empty or comments-only file (None), line
    and block comments anywhere outside strings, trailing commas; a
    ValueError on anything else."""
    import json as _json, re as _re
    if text.startswith("\ufeff"):
        text = text[1:]
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1]); i += 2; continue
            if c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True; out.append(c); i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i); i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2); i = n if j < 0 else j + 2
        else:
            out.append(c); i += 1
    text = "".join(out)
    if not text.strip():
        return None
    text = _re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        return _json.loads(text)
    except ValueError as e:
        raise ValueError(str(e))
KIND_ID_AMBIGUOUS = 0
KIND_AMBIGUOUS = (KIND_ID_AMBIGUOUS, "", "")
KIND_ID_COLOR_GREENISH = 4


class QuickPanelItem:
    """sublime.QuickPanelItem as the real one (sublime.py 4326-4356 in 4213
    and 4215): it takes whatever it is given; what the host refuses comes
    out when the panel is shown (checked_quick_panel)."""

    __slots__ = ["trigger", "details", "annotation", "kind"]

    def __init__(self, trigger, details="", annotation="",
                 kind=KIND_AMBIGUOUS):
        self.trigger, self.details = trigger, details
        self.annotation, self.kind = annotation, kind

    def __repr__(self):
        return ("QuickPanelItem(%r, details=%r, annotation=%r, kind=%r)"
                % (self.trigger, self.details, self.annotation, self.kind))


def checked_quick_panel(items, on_select, flags=0, selected_index=-1,
                        on_highlight=None, placeholder=None):
    """Every fake show_quick_panel calls this first: Window.show_quick_panel
    as the real one builds what it sends to sublime_api (sublime.py
    1856-1884 in 4213 and 4215, copied), then the host's refusal of a text
    field that is not a str: TypeError 'String required'. Measured only
    for an annotation of None (v32-F1, both builds); the same refusal of a
    non-str trigger, details, kind name or placeholder is inferred from
    sublime.py (the coordinator's call).
    It raises what they raise, so a row Sublime refuses fails here too --
    fakes that took anything hid v32-F1, a no-renderer panel that never
    showed. Returns `items`, for the fake to record."""
    item_tuples = []
    if len(items) > 0:
        for item in items:
            if isinstance(item, str):
                item_tuples.append(item)
            elif isinstance(item, (list, tuple)):
                item_tuples.append((item[0], "\x1f".join(item[1:])))
            elif isinstance(item, QuickPanelItem):
                details = "\x1f".join(item.details) if isinstance(
                    item.details, (list, tuple)) else item.details
                if item.annotation != "" \
                        or item.kind != (KIND_ID_AMBIGUOUS, "", ""):
                    kind_letter = 0
                    if isinstance(item.kind[1], str) \
                            and len(item.kind[1]) == 1:
                        kind_letter = ord(item.kind[1])
                    item_tuples.append((item.trigger, details,
                                        item.annotation,
                                        (item.kind[0], kind_letter,
                                         item.kind[2])))
                elif details is not None and details != "":
                    item_tuples.append((item.trigger, details, True))
                else:
                    item_tuples.append(item.trigger)
            else:
                raise TypeError("items must contain only str, list, tuple or "
                                "QuickPanelItem objects")
    texts = [placeholder or ""]
    for sent in item_tuples:
        if not isinstance(sent, tuple):
            texts.append(sent)          # a str item, or a bare trigger
            continue
        texts += sent[:2]
        if len(sent) == 4:
            texts += [sent[2], sent[3][2]]
    if not all(isinstance(text, str) for text in texts):
        raise TypeError("String required")
    return items


class ListInputItem:
    def __init__(self, text, value, details="", annotation="", kind=KIND_AMBIGUOUS):
        self.text, self.value, self.details = text, value, details
        self.annotation, self.kind = annotation, kind
ENCODED_POSITION = 1
TRANSIENT = 4
def active_window(): return _windows[0] if _windows else None
# Whatever windows a probe has registered. find_view() looks past the window
# it was given, and the two-viewers-for-one-document case is only reachable
# through this call.
_windows = []
class _Editor:
    """The one window every view a probe registers with made() is open in:
    what liveness asks of the editor (viewer.live, 15g: a view is open when
    some window lists it, and a Viewer whose view no window lists hands
    itself over). A view answering is_valid() False is not listed."""
    def id(self): return -1
    def views(self, include_transient=False):
        return [fresh(v) for v in _made if v.is_valid()]
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None
_made = []
_EDITOR = _Editor()
def made(view):
    """`view` is open in the editor's window (_Editor)."""
    _made.append(view)
    return view
def windows(): return list(_windows) + ([_EDITOR] if _made else [])
def error_message(msg): _errors.append(msg)
_errors = []


class View(ViewPhantoms):
    """The real module's class, as far as the declined-reload rule's (b)
    reads it at a pre (design 1.5): a probe's view that subclasses this has
    a `run_command(self, cmd, args=None)` frame in module `sublime`, its
    locals named as the real one's. `_run` is what the probe's view does
    with it. Its phantoms are its buffer's (ViewPhantoms)."""

    def run_command(self, cmd, args=None):
        return self._run(cmd, args)

    def _run(self, cmd, args):
        return None


# -- Copy > Image's clipboard route, in the harness (copy-image design v4.1
# 10.14, rows 5.12-5.14) -------------------------------------------------
#
# core/clipboard.route() is None wherever no route can run -- on a
# headless Linux host there is no display -- so every probe would run with
# no scan at all, and the suite would no longer show the scan living beside
# find, SyncTeX and scrolling (G3); where a display is set it would be a
# real tool's route. So the harness's default is a fake PRESENT route,
# which never touches a clipboard; a row sets ROUTE[0] to None (5.12), to
# a callable that raises (5.13), or to REAL_ROUTE[0], the module's own
# route_status() (6.6, with the probe's display variables cleared), or a
# callable of its own that asks that one on a world of its making. The
# package's clipboard module is patched as it is imported -- its
# route_status(), which its route() asks -- and nothing in core/ knows
# about it. With PDFPANE_COUNT_SCANS set, each scan job the
# viewer runs is counted, and the count printed at exit (row 5.14).

import atexit as _atexit
import importlib.abc as _abc
import importlib.machinery as _machinery
import sys as _sys


class FakeRoute:
    """A present clipboard route that writes nothing anywhere: the clipboard
    stub of the copy job's rows (design v4 S8). Its baseline is a plain call
    that reads nothing (READ_AT_PRESS, None); a write is recorded --
    `writes` holds each one's PNG and PAM bytes and its baseline, read at
    the call -- and answered by `answer(png, pam, baseline, current)`, which
    a row sets; with none it raises, so a write no row asked for fails
    loudly."""

    name = "fake"
    READ_AT_PRESS = True

    def __init__(self, answer=None):
        self.answer = answer
        self.writes = []

    def sequence(self):
        return None

    def write(self, png_path, pam_path, baseline, current=None):
        with open(png_path, "rb") as png, open(pam_path, "rb") as pam:
            self.writes.append((png.read(), pam.read(), baseline))
        if self.answer is None:
            raise RuntimeError("the harness's fake clipboard route writes "
                               "nothing")
        return self.answer(png_path, pam_path, baseline, current)


#: What the patched clipboard.route_status() answers: a route, None, or a
#: callable whose call is the answer -- a route, None or (route, why) --
#: and which may raise.
ROUTE = [FakeRoute()]
#: The clipboard module's own route_status(), kept as the patch replaces
#: it.
REAL_ROUTE = []
#: Scan jobs run (Viewer._read_pictures calls), with PDFPANE_COUNT_SCANS.
SCANS = [0]


def _route_status(*_args, **_kwargs):
    answer = ROUTE[0]
    if callable(answer) and not isinstance(answer, FakeRoute):
        answer = answer()
    if isinstance(answer, tuple):
        return answer
    return answer, None if answer is not None else "the harness's ROUTE"


class _Patched(_abc.Loader):
    def __init__(self, real, patch):
        self.real, self.patch = real, patch

    def create_module(self, spec):
        return self.real.create_module(spec)

    def exec_module(self, module):
        self.real.exec_module(module)
        self.patch(module)


def _patch_clipboard(module):
    REAL_ROUTE[:] = [module.route_status]
    module.route_status = _route_status


def _patch_viewer(module):
    real = module.Viewer._read_pictures

    def counted(self, *args, **kwargs):
        SCANS[0] += 1
        return real(self, *args, **kwargs)
    module.Viewer._read_pictures = counted


def _patch_viewer_made(module):
    """Every Viewer this module makes is known to laid_out.py, so a probe's
    fake view can answer the extent Sublime answers once it has laid the
    document out (fresh-open landings, step 0); and with
    PDFPANE_COUNT_SCANS, the scan jobs counted (_patch_viewer)."""
    try:
        import laid_out
    except ImportError:
        laid_out = None
    if laid_out is not None:
        laid_out.track_module(module)
    if os.environ.get("PDFPANE_COUNT_SCANS"):
        _patch_viewer(module)
    _patch_pushes(module)


def _patch_pushes(module):
    """Every push of a Viewer classified (PUSHES, row ap0): a PhantomSet
    update in it is the full path; none, with exactly one query of one id
    (the canary), the trusted path. Said at exit when a push was made, so a
    run's log names the probes that took the trusted path."""
    real = module.Viewer.apply_phantoms

    def apply_phantoms(self, *args, **kwargs):
        updates, queries = API["update"], len(QUERIES)
        try:
            return real(self, *args, **kwargs)
        finally:
            asked = QUERIES[queries:]
            if API["update"] != updates:
                PUSHES["full"] += 1
            elif asked == [1]:
                PUSHES["trusted"] += 1
            else:
                PUSHES["none"] += 1
    apply_phantoms.__name__ = real.__name__
    apply_phantoms.__qualname__ = real.__qualname__
    apply_phantoms.__doc__ = real.__doc__
    apply_phantoms.__wrapped__ = real
    module.Viewer.apply_phantoms = apply_phantoms
    if not _said_pushes:
        _said_pushes.append(True)
        _atexit.register(_say_pushes)


_said_pushes = []


def _say_pushes():
    if PUSHES["trusted"] or PUSHES["full"]:
        print("harness: pushes trusted %d, full %d, none %d"
              % (PUSHES["trusted"], PUSHES["full"], PUSHES["none"]))


class _Finder(_abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.endswith(".core.clipboard"):
            patch = _patch_clipboard
        elif name.endswith(".core.viewer"):
            patch = _patch_viewer_made
        else:
            return None
        spec = _machinery.PathFinder.find_spec(name, path, target)
        if spec is None or spec.loader is None:
            return spec
        spec.loader = _Patched(spec.loader, patch)
        return spec


_sys.meta_path.insert(0, _Finder())

# And the real clipboard tools never run from a probe: under WSLg they reach
# his Windows clipboard (clipboard_guard.py, review 6's C4).
import clipboard_guard as _clipboard_guard  # noqa: E402
_clipboard_guard.install()

if os.environ.get("PDFPANE_COUNT_SCANS"):
    _atexit.register(lambda: print("harness: %d scan job(s)" % SCANS[0]))

"""The fake Sublime the colour-scheme probes drive: scheme_probe.py (step 4)
and scheme_follow_probe.py (box 25). Not a probe itself.

The fake views resolve their scheme the way Sublime does: their own
setting over the window's project over Preferences, "auto" by the OS, a
named scheme from a table and one of ours read back from the disk. An
output panel does not inherit the project (4213, measured): its parent is
Preferences. A view's settings fire their own add_on_change callbacks
INSIDE the set or erase that changed them, where `get` is already fresh
(4213, M10 and M17).

The Preferences hook runs INSIDE the set that changed Preferences, and
there every view that inherits its scheme still answers the OLD one; once
the set has returned it answers the new one (4213, 36 of 36, PLAN item 1
step 4). switch(), prefs_set() and picker_hover() model exactly that.
`LAG` -- a view whose style() answers the old scheme once after its own
set -- is refuted on 4213 (PLAN item 1 step 4) and off by default; P0 and
two sections of scheme_probe.py keep it, to show what a lagging build
would cost.

Two clocks, one queue. `second()` stands for about a second passing:
every timer queued fires once, and whatever they queue waits for the next
second (scheme_probe.py's step-4 checks). `tick(ms)` is a real clock: the
0 ms queue first, then every timer in the order it comes due, the resource
index catching up after each step (the box-25 checks). The models a check
runs under are MODEL (M17: a Preferences set also fires every PDF tab's
own callback inside it, measured; FIRES: a same-value Preferences set
fires the hook, unmeasured) and SWITCH (CLOSE_ACT: closing the picker
activates the focused PDF tab, unmeasured; LIST_MS: a new file is listed
only that long after it appears, about 470 ms on 4213). `Picker` is
Default/ui.py's ColorSchemeInputHandler, line by line.

The stub lists a file under `User/` only when `sublime.index_resources()`
says the scan has caught up, so a scheme applied too early is seen.
"""
import atexit
import builtins
import json
import os
import shutil
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core import scheme
from PdfPane.core.layout import Layout

FAIL = []


def check(label, ok, detail=""):
    print("%s%-70s %s %s" % (LABEL_PREFIX[0], label, "PASS" if ok else "FAIL",
                             detail))
    if not ok:
        FAIL.append(LABEL_PREFIX[0] + label)


LABEL_PREFIX = [""]     # the model a check ran under, for its output line

HARNESS = os.path.dirname(os.path.abspath(__file__))
SCRATCH = tempfile.mkdtemp(prefix="pdfpane scheme ")
# Gone however the run ends: a check that raises must not leave it.
atexit.register(shutil.rmtree, SCRATCH, True)
PACKAGES = os.path.join(SCRATCH, "Sublime Text", "Packages")
os.makedirs(PACKAGES)
sublime._packages[0] = PACKAGES
FOLDER = os.path.join(PACKAGES, "User", "PdfPane")

# The schemes Sublime finds by name, with what style() reads (round 20c).
MARIANA, BREAKERS = "Mariana.sublime-color-scheme", "Breakers.sublime-color-scheme"
SIXTEEN, NEVER = "Sixteen.sublime-color-scheme", "Never.sublime-color-scheme"
BLOCKED = "Blocked.sublime-color-scheme"
NAMED = {MARIANA: ("#303841", "#d8dee9"),
         BREAKERS: ("#fcfdfd", "#333333"),
         SIXTEEN: ("#f5f5f5", "#474b4f"),
         NEVER: ("#123456", "#abcdef"),
         BLOCKED: ("#654321", "#fedcba")}
HOVERED = ["Hover%02d.sublime-color-scheme" % i for i in range(30)]
NAMED.update((name, ("#10%02x%02x" % (i, i), "#e0e0e0"))
             for i, name in enumerate(HOVERED))
# What a view draws for a scheme key it holds as null, when the fixture's
# NULL[0] is "holds": M11's measured white background; the foreground is
# the fixture's assumption (unmeasured).
NULL_DRAWN = ("#ffffff", "#000000")


def resource(name):
    """Where the plan puts one of ours, as a resource path."""
    return "Packages/User/PdfPane/" + scheme.file_name(*NAMED[name])


def on_disk(name):
    return os.path.join(FOLDER, scheme.file_name(*NAMED[name]))


ERRORS = []         # what Sublime would log
OS = ["light"]      # the OS appearance "auto" follows
LAG = [False]       # style() answers the old scheme once after a set (refuted)
# How a panel treats an own null (P16): None, a null is a value like any;
# "holds", it draws NULL_DRAWN; "erases", a set of null leaves no key.
NULL = [None]

# Every file opened under the fake Packages/, counted at open().
WRITES, READS = [], []
WRITTEN = set()
_open = builtins.open


def counting_open(file, mode="r", *args, **kwargs):
    opened = _open(file, mode, *args, **kwargs)      # counted if it opens
    if str(file).startswith(PACKAGES):
        if "w" in mode:
            WRITES.append(os.path.basename(file))
            WRITTEN.add(str(file))
        else:
            READS.append(os.path.basename(file))
    return opened


builtins.open = counting_open


def contents(name):
    """One of our files as it is on the disk, or None if it is not there."""
    try:
        with _open(on_disk(name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def ours():
    return sorted(os.listdir(FOLDER)) if os.path.isdir(FOLDER) else []


class Settings(sublime._Settings):
    """A view's own settings over its window's project over Preferences."""

    def __init__(self, parent=None, view=None):
        sublime._Settings.__init__(self)
        self.parent = parent
        self.view = view
        self.keys_set = []
        self.sets = []              # (key, value), in order
        self.callbacks = {}

    def add_on_change(self, tag, fn):
        self.callbacks.setdefault(tag, []).append(fn)

    def clear_on_change(self, tag):
        self.callbacks.pop(tag, None)

    def _changed(self):
        # Inside the set, as on 4213 (M17); get is fresh in it (M10).
        for fns in list(self.callbacks.values()):
            for fn in list(fns):
                fn()

    def erase(self, k):
        # Only an own key changes (N3): erasing what is inherited does nothing.
        if k in self:
            dict.__delitem__(self, k)
            self._changed()

    def get(self, k, d=None):
        if k in self:
            return dict.get(self, k)
        return self.parent.get(k, d) if self.parent is not None else d

    def set(self, k, v):
        self.keys_set.append(k)
        view = self.view
        if view is not None and k.endswith("color_scheme"):
            # Round 20c: a scheme file applied before Sublime has listed it.
            if view.tab and str(v).startswith("Packages/") \
                    and v not in sublime.find_resources(v.rsplit("/", 1)[1]):
                ERRORS.append("Unable to find %s" % v)
            if LAG[0] and view.stale is None:
                view.stale = view.style_now()
            if v is None and NULL[0] == "erases" and not view.tab:
                self.sets.append((k, v))
                if k in self:
                    dict.__delitem__(self, k)
                self._changed()
                return
        self.sets.append((k, v))
        dict.__setitem__(self, k, v)
        self._changed()

    def put(self, **values):
        """As the reader, a project, or a restored session sets them."""
        for k, v in values.items():
            dict.__setitem__(self, k, v)


PREFS = Settings()
PREFS.put(color_scheme=MARIANA, light_color_scheme=BREAKERS,
          dark_color_scheme=MARIANA)


def _holds_null(own, key):
    """Does this layer stack hold `key` as a null somewhere it is read?"""
    layer = own
    while layer is not None:
        if key in layer:
            return dict.get(layer, key) is None
        layer = layer.parent
    return False


def style_of(own):
    name = own.get("color_scheme")
    if name == "auto":
        name = own.get("%s_color_scheme" % OS[0])
    if name is None:
        if NULL[0] == "holds" and _holds_null(own, "color_scheme"):
            bg, fg = NULL_DRAWN
            return {"background": bg, "foreground": fg, "caret": "#fac863"}
        return {}                           # a scheme set to nothing
    if name in NAMED:
        bg, fg = NAMED[name]
    else:
        try:
            with _open(os.path.join(PACKAGES, *name.split("/")[1:]),
                       encoding="utf-8") as f:
                made = json.load(f)["globals"]
            bg, fg = made["background"], made["foreground"]
        except OSError:
            # Gone from the disk: Sublime says so, and draws something
            # else. Magenta, so no check can mistake it for a scheme.
            ERRORS.append("Unable to find %s" % name)
            bg, fg = "#ff00ff", "#ff00ff"
    return {"background": bg, "foreground": fg, "caret": "#fac863"}


class Selection(list):
    def clear(self): del self[:]
    def add(self, region): self.append(region)


VIEWS = []          # every view made, for the frozen and stale models


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    _next = [300]

    def __init__(self, window, tab=True):
        VIEWS.append(self)
        FakeView._next[0] += 1
        self._id = FakeView._next[0]
        self._w = window
        self.tab = tab
        self.stale = None       # the old style, for one read after a set
        self.frozen = None      # the old style, until the set has returned
        self._s = Settings(window.project, view=self)
        self._st = {}
        self._sel = Selection()
        self._text = ""
        self.y = 0.0
        self.shown = True       # a selected sheet of its group (in sight)

    def own(self, key):
        """The view's OWN value, not what it inherits."""
        return dict.get(self._s, key)

    def style_now(self):
        return style_of(self._s)

    def style(self):
        if self.frozen is not None:
            return self.frozen
        if self.stale is not None:
            answer, self.stale = self.stale, None
            return answer
        return self.style_now()

    def id(self): return self._id
    def sheet(self): return FakeSheet(self._id)
    def element(self): return None             # a view, not a widget
    def buffer_id(self): return self._id    # one buffer per fake view
    def is_valid(self): return True
    def window(self): return self._w
    def settings(self): return self._s
    def line_height(self): return 18.0
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 700.0)
    def layout_extent(self): return (900.0, 40000.0)
    def set_viewport_position(self, p, a=True): self.y = p[1]
    def text_point(self, r, c): return r
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def size(self): return len(self._text)
    def set_read_only(self, ro): pass
    def set_scratch(self, v): pass
    def assign_syntax(self, s): pass
    # retarget() names no file here, so the tab never names one: the save
    # net's prepare_view retargets a tab only when it names another file.
    def file_name(self): return None
    def retarget(self, p): pass
    def sel(self): return self._sel

    def run_command(self, n, a=None):
        if n == "pdf_pane_replace":
            self._text = a["text"]


class FakeSheet:
    def __init__(self, sheet_id): self._id = sheet_id
    def id(self): return self._id


class FakeWindow:
    _next = [10]

    def __init__(self, **project):
        FakeWindow._next[0] += 1
        self._id = FakeWindow._next[0]
        self.project = Settings(PREFS)
        self.project.put(**project)
        self.panels = {}
        self.created = []
        self.shown = []

    def id(self): return self._id
    def is_valid(self): return True

    def active_view(self):
        return next((view for view in VIEWS
                     if view.window() is self and view.tab), None)

    def get_view_index(self, view):
        return (0, 0) if view.window() is self else (-1, -1)

    def selected_sheets_in_group(self, group):
        """The views of this window `shown` (in sight), as sheets."""
        return [view.sheet() for view in VIEWS
                if view.window() is self and view.tab and view.shown]

    def project_data(self):
        # Per call (N5): None with no project, the dict once one is set.
        own = dict(self.project)
        return {"settings": own} if own else None

    def find_output_panel(self, name):
        return self.panels.get(name)

    def create_output_panel(self, name, unlisted=False):
        self.created.append((name, unlisted))
        panel = self.panels[name] = FakeView(self, tab=False)
        panel._s.parent = PREFS     # an output panel does not inherit the project (b1)
        return panel

    def run_command(self, name, args=None):
        self.shown.append((name, args))


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    speed_factor = 1.0


PUSHED = []
STRETCHED = []          # each recorded invalidate's stretch, in order
# The poll heartbeat and the buffer repair are not scheme code: an
# activation (listener.on_activated_async) queues ensure_buffer and the
# restyle exactly as in the editor, and the fake keeps the first two out.
V._ticking = True


def open_tab(window, loaded=True):
    """What _open_pdf does, down to the Viewer; its layout is set by hand,
    or left unset for a tab still loading."""
    view = FakeView(window)
    V.prepare_view(view, "/tmp/x.pdf")
    viewer = V.Viewer(view, "/tmp/x.pdf", FakeBackend())
    V.VIEWERS[view.id()] = viewer
    viewer.apply_phantoms = lambda *blocks, **reflow: PUSHED.append(
        ("phantoms", view.id()))
    viewer.invalidate = lambda keep_anchor=True, stretch=False: (
        PUSHED.append(("invalidate", view.id())),
        STRETCHED.append(stretch))
    viewer.prepare_sync = lambda: None
    viewer.ensure_buffer = lambda: False
    if loaded:
        viewer.layout = Layout([Box() for _ in range(4)], chrome=24.0)
        viewer.layout.set_width(800)
        viewer.width = 800
        viewer.refresh_placeholder()
    return view, viewer


def tint(name):
    bg, fg = (int(c[1:], 16) for c in NAMED[name])
    return (fg, bg)


def second():
    """About a second passes: every timer queued now fires, once."""
    for view in VIEWS:
        view.frozen = None
    for _ in range(len(sublime._delayed)):
        sublime.drain_delayed(limit=1)


def tabs_of_all():
    return [view for view in VIEWS if view.tab]


def _freeze_inheriting():
    """Inside a Preferences set: every view that inherits its scheme still
    answers the old one. The views frozen, to thaw once the set returns."""
    frozen = []
    for view in VIEWS:
        if view.own("color_scheme") is None and view.frozen is None:
            view.frozen = view.style_now()
            frozen.append(view)
    return frozen


def _fire_tabs():
    """M17: a Preferences set fires every PDF tab's own callback inside it,
    after the hook (measure2 M17: 'it also fired when Preferences'
    color_scheme changed although B holds its own')."""
    if MODEL["M17"]:
        for view in tabs_of_all():
            view._s._changed()


def switch(**prefs):
    """The reader changes Preferences. The hook runs INSIDE the set, where a
    view that inherits its scheme still answers the old one (4213, 36 of
    36); once the set has returned it answers the new one, and the 0 ms
    queue runs. Under LAG nothing thaws until the next second()."""
    frozen = _freeze_inheriting()
    PREFS.put(**prefs)
    V.preferences_changed()
    _fire_tabs()
    if not LAG[0]:
        for view in frozen:
            view.frozen = None
    sublime.drain()


def looks_queued():
    return len(sublime._delayed)


def picker_hover(name, tabs):
    """ui.py:141-143 in one step: Preferences first (the hook runs inside),
    then the raw name on each overridden view, then the 0 ms queue once
    update_cs returns."""
    frozen = _freeze_inheriting()
    PREFS.put(color_scheme=name)
    V.preferences_changed()
    _fire_tabs()
    for view in frozen:
        view.frozen = None
    for tab in tabs:
        tab.settings().set("color_scheme", name)
    sublime.drain()


def picker_confirm(originals, name, fires):
    """ui.py:97-98 confirm() -> reset_views() (each overridden view's
    original set back), then run() (ui.py:15-22) sets color_scheme to the
    name Preferences already holds. Whether that same-value set fires the
    hook is UNMEASURED, so both are modelled."""
    for tab, original in originals:
        tab.settings().set("color_scheme", original)
    if fires:
        switch(color_scheme=name)
    sublime.drain()


def project_set(window, drop=(), **keys):
    """set_project_data without a project file: the keys reach the window's
    views in the same call and no project event fires (4213, M13); every
    PDF tab's own callback in that window fires inside it (measure2). With a
    file, the caller runs listener.on_post_save_project_async after it."""
    window.project.put(**keys)
    for key in drop:
        if key in window.project:
            dict.__delitem__(window.project, key)
    for view in tabs_of_all():
        if view.window() is window:
            view._s._changed()


def settle(n=4):
    for _ in range(n):
        second(); sublime.drain(); sublime.index_resources()


def one_timer():
    second(); sublime.drain(); sublime.index_resources()


def listed(*names):
    """Each pair's file written and indexed, as an earlier session left it."""
    os.makedirs(FOLDER, exist_ok=True)
    for name in names:
        with _open(on_disk(name), "w", encoding="utf-8", newline="\n") as f:
            f.write(scheme.text(*NAMED[name]))
    sublime.index_resources()
    for path in sublime._indexed:
        _born[path] = -10 ** 9


# ------------------------------------------------- the real clock (box 25)

MODEL = {"M17": False, "FIRES": False}
SWITCH = {"CLOSE_ACT": False, "LIST_MS": 0}
_born = {}          # resource path -> when the index first saw it
_real_index = sublime.index_resources


def _index_delayed():
    """LIST_MS: a NEW file is listed only that long after it appears."""
    _real_index()
    if not SWITCH["LIST_MS"]:
        return
    keep = []
    for path in sublime._indexed:
        first = _born.setdefault(path, sublime._now[0])
        if sublime._now[0] - first >= SWITCH["LIST_MS"]:
            keep.append(path)
    sublime._indexed[:] = keep


sublime.index_resources = _index_delayed
DEFAULT_CS = "Mariana.sublime-color-scheme"


def tick(ms):
    """`ms` pass: the 0 ms queue first, then each timer as it comes due,
    the resource index catching up after every step."""
    end = sublime._now[0] + ms
    n = 0
    while True:
        n += 1
        if n > 5000:
            raise RuntimeError("tick: more than 5000 timers in %d ms: a loop"
                               % ms)
        if sublime._pending:
            sublime._pending.pop(0)()
            sublime.index_resources()
            continue
        due = [timer for timer in sublime._delayed if timer[0] <= end]
        if not due:
            break
        timer = min(due)
        sublime._delayed.remove(timer)
        sublime._now[0] = max(sublime._now[0], timer[0])
        for view in VIEWS:
            view.frozen = None
        timer[2]()
        sublime.index_resources()
    sublime._now[0] = end


def at_once():
    """The 0 ms queue only: what runs straight after a command returns."""
    tick(0)


def quiet(limit_ms=20000):
    """Run until nothing is queued; the time it took, or None for a loop."""
    start = sublime._now[0]
    while sublime._pending or sublime._delayed:
        if sublime._now[0] - start > limit_ms:
            return None
        tick(100)
    return sublime._now[0] - start


def prefs_set(key, value, fires_same=None):
    """Preferences.set as on 4213: the hook inside it, inheriting views
    frozen on the old scheme inside it, every PDF tab's own callback fired
    after the hook under M17; the 0 ms queue runs after the caller
    returns. A same-value set fires the hook only under FIRES."""
    if fires_same is None:
        fires_same = MODEL["FIRES"]
    same = dict.get(PREFS, key) == value
    frozen = _freeze_inheriting()
    PREFS.put(**{key: value})
    if not same or fires_same:
        V.preferences_changed()
        _fire_tabs()
    for view in frozen:
        view.frozen = None


class Picker:
    """Default/ui.py's ColorSchemeInputHandler (the Name list), for one
    window: update_cs 250 ms after a highlight, the overridden views found
    once per session at the first update_cs that moved Preferences,
    is_view_specific as ui.py:246-264, reset_views on Enter and Esc, then
    run()'s Preferences set after Enter or cancel()'s after Esc."""

    def __init__(self, window, visible):
        self.window, self.visible = window, visible   # active view per group
        self.original = PREFS.get("color_scheme", DEFAULT_CS)
        self.views = None
        self.last = None

    def is_view_specific(self, view):
        vcs = view.settings().get("color_scheme", DEFAULT_CS)
        data = self.window.project_data()
        pcs = data.get("settings", {}).get("color_scheme") \
            if data is not None else None
        gcs = PREFS.get("color_scheme")
        if pcs is not None and vcs != pcs:
            return True
        return vcs != gcs

    def overridden(self, find=True):
        if self.views is None:
            if not find:
                return []
            if PREFS.get("color_scheme") == self.original:
                return []
            found = []
            for view in self.visible:
                cs = view.settings().get("color_scheme", DEFAULT_CS)
                if self.is_view_specific(view):
                    found.append((view, cs))
            self.views = found
        return self.views

    def highlight(self, name):
        self.last = name

        def update_cs():
            if name != self.last:
                return
            if PREFS.get("color_scheme") == name:
                return
            prefs_set("color_scheme", name)
            for view, _ in self.overridden():
                view.settings().set("color_scheme", name)
        sublime.set_timeout(update_cs, 250)

    def reset_views(self):
        for view, original in self.overridden(find=False):
            view.settings().set("color_scheme", original)

    def closed(self):
        """CLOSE_ACT: the palette closed and the focused PDF tab
        (visible[0]) is activated again, through the real listener."""
        if SWITCH["CLOSE_ACT"] and self.visible \
                and self.visible[0].id() in V.VIEWERS:
            listener.on_activated_async(self.visible[0])

    def enter(self):
        self.reset_views()                              # confirm()
        prefs_set("color_scheme", self.last or self.original)   # run()
        self.closed()

    def esc(self):
        self.reset_views()                              # cancel()
        prefs_set("color_scheme", self.original)
        self.closed()


def name_of(path):
    return (path or "None").rsplit("/", 1)[-1]


def wears_prefs(tab):
    """A tab in a window whose project names no scheme wears
    Pages(Preferences)."""
    return tab.own("color_scheme") == resource(PREFS.get("color_scheme"))


def setup(tinted=True, project=None):
    """A window and a PDF tab, every file of Breakers, Sixteen and Mariana
    written and listed, Preferences back on Mariana, the tab tinted."""
    window = FakeWindow(**(project or {}))
    tab, viewer = open_tab(window)
    tick(3000)
    for name in (BREAKERS, SIXTEEN, MARIANA):
        prefs_set("color_scheme", name)
        tick(3000)
    appear("scheme" if tinted else None)
    tick(3000)
    del ARMS[:]
    return window, tab, viewer


# ----------------------------------------------- what the reader sees

TINTS = {tint(name): name for name in NAMED}


def paper(viewer):
    """The paper the pages wear: the scheme whose tint it is."""
    name = TINTS.get(viewer.tint)
    return name.split(".")[0][:7] if name else (
        "none" if viewer.tint is None else "?")


def short(path):
    if path and str(path).startswith("Packages/User/PdfPane/"):
        for name in NAMED:
            if path == resource(name):
                return "P(" + name.split(".")[0][:7] + ")"
        return "P(?)"
    return name_of(path).split(".")[0][:9]


def trace(tabs, until_ms, step=10):
    """(ms, (scheme, paper) per tab, re-renders so far) at each change."""
    out, last = [], None
    start = sublime._now[0]
    while sublime._now[0] - start <= until_ms:
        now = tuple((short(tab.own("color_scheme")),
                     paper(V.VIEWERS[tab.id()])) for tab in tabs) \
            + (len(PUSHED),)
        if now != last:
            out.append((sublime._now[0] - start,) + now)
            last = now
        tick(step)
    return out


def papers_of(rows):
    return [p for row in rows for (_, p) in row[1:-1]]


def tab_paper(tab):
    """The paper the tab's own scheme gives (what surrounds the pages)."""
    st = tab.style_now()
    pair = (st.get("background"), st.get("foreground"))
    for name, colours in NAMED.items():
        if colours == pair:
            return name.split(".")[0][:7]
    return "?"


def landed_within(cond, limit_ms):
    start = sublime._now[0]
    while sublime._now[0] - start <= limit_ms:
        if cond():
            return sublime._now[0] - start
        tick(10)
    return None


# ------------------------------------------------- spies, state, a check

ARMS = []           # who armed the settle timer, by the caller's name
_real_arm = V._settle_later


def _spy_arm():
    ARMS.append(sys._getframe(1).f_code.co_name)
    return _real_arm()


V._settle_later = _spy_arm
listener = P.PdfPaneListener()


def reset():
    """Every check starts from nothing: no viewer, no reading, no timer, an
    empty folder of ours, Preferences on Mariana, the clock at 0."""
    for state in (V._scheme_settled, V._scheme_candidate, V._scheme_waiting,
                  V._hidden_panels, V.VIEWERS, V._scheme_worn,
                  V._scheme_foreign, V._scheme_read_lately,
                  V._scheme_given_up, V._scheme_listed, V._scheme_checked,
                  V._scheme_said, V._scheme_woken):
        state.clear()
    V._scheme_gen = V._scheme_fired = 0
    V._scheme_setting = None
    del sublime._pending[:], sublime._delayed[:]
    sublime._now[0] = 0
    LAG[0] = False
    NULL[0] = None
    OS[0] = "light"
    SWITCH.update(CLOSE_ACT=False, LIST_MS=0)
    del VIEWS[:]            # the views of earlier checks are gone with them
    PDFPANE.erase("page_appearance")
    V._previewed[0] = None
    V._seen_choice[0] = None
    PREFS.clear()
    PREFS.put(color_scheme=MARIANA, light_color_scheme=BREAKERS,
              dark_color_scheme=MARIANA)
    del PUSHED[:], ERRORS[:], ARMS[:], WRITES[:], READS[:], STRETCHED[:]
    shutil.rmtree(FOLDER, True)         # the fixture's own scratch folder
    _born.clear()
    sublime.index_resources()


PDFPANE = sublime.load_settings("PdfPane.sublime-settings")


def appear(value):
    """page_appearance through the SETTING, as the reader sets it (hue rev3,
    F3: a Viewer attribute set by hand is undone by the next restyle); None
    erases it. Every tab restyled, as the settings callback does."""
    if value is None:
        PDFPANE.erase("page_appearance")
    else:
        PDFPANE.set("page_appearance", value)
    V._previewed[0] = None
    V.restyle_all()


def guarded(name, fn):
    """One check from nothing; an exception is that check's FAIL."""
    reset()
    try:
        fn()
    except Exception:
        check(name + " (raised)", False,
              traceback.format_exc().strip().splitlines()[-1])

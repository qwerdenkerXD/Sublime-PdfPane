"""Find All's list in the bottom panel (find-all design v3.7, build step 3;
rows L1-L3f, L6, L7, L11, L13-L16, L19, L25-L30, S1-S3, S5-S8, S10, T8b,
T18 and T19, the panel's halves; v3.6/v3.7's one source for identity, I1-I4,
I6, I7, I11-I15, I18, S11; review 5's N-a and N-b; review 6's G1-G4, F5; rule 0.7's B1-B4, B6-B12; review 7's R7-A, R7-01, R7-05); RF1-RF3, Find All again after Escape
lands no parked step (refind-step); FT-*, E-* and AL-*, the find target is
the view in front (X-FIND-NOTARGET's rule, 2026-11-30, and its three
attacks). `matches_probe.py L3 S2` runs those rows.

The real core/matches.py, findui.py, pdfpane.py's commands and listener, and
the Viewer's list driver; the Sublime around them is a fake built from what
the dev rig measured on 4215 and 4213 (find-all rig/README.txt) and nothing
kinder:

  * the panel (FakePanel) is a real buffer (buffer_view's): a second
    create_output_panel empties it, drops its regions and collapses its
    phantoms to Region(0, 0), keeping its settings (R2); show_panel does
    not focus it, focus_view does (R1); it is read-only, and a write to it
    while read-only is refused, as Sublime refuses one;
  * every API insert fires ONE on_selection_modified, synchronously, inside
    the write, reporting the caret unchanged; an API caret move fires none
    (RT3). A keypress (`press`) fires one, as the editor does;
  * a phantom or a region at size() stays put through an append; only a
    caret there follows the insert (R5);
  * undo is the buffer's own history, which clear_undo_stack empties (R3:
    the history exists, read-only blocks it);
  * a status set on the panel view never shows: it is recorded so a check
    can say it was set at all (R3, px);
  * a window has groups of views and selected sheets per group: a sheet
    covered by another tab of its group is not in sight (RT1);
  * key bindings are chosen from the shipped keymap by their contexts, the
    last matching one winning, as Sublime's last-loaded rule does (M7);
    no match is Sublime's own key (`keys`).

Where the fake is unreal: no layout, no pixels, no scroll event; clicks on
the PDF's paper are not modelled (0.6 says they raise nothing). What only
the rig can say is in the README's R9, RT10, RT13 and RT14.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 matches_probe.py [ROW ...]
"""
import contextlib
import html
import json
import ntpath
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, BAR
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.findui as F
import PdfPane.core.matches as M
from PdfPane.core import declined, listing, pdftext
from PdfPane.core import renderer as R
from PdfPane.core.layout import Layout

sublime.Phantom = RealPhantom
PKG = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(
    __file__)), "PdfPane"))
FIX = os.path.join(PKG, "tests", "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
ONLY = set(sys.argv[1:])
FAIL = []
TMP = tempfile.mkdtemp(prefix="matches probe ")      # a space, on purpose
listener = P.PdfPaneListener()


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def fake_sidecar(path, pages, kind="pdf", ns=None):
    """A SyncTeX file rule R reads whole (synctex.sidecar_facts): synctex's
    preamble with `Output:<kind>`, one sheet per page, gzipped as TeX
    writes it; its mtime `ns` when given."""
    import gzip
    lines = ["SyncTeX Version:1", "Input:1:./fake doc.tex",
             "Output:%s" % kind, "Magnification:1000", "Unit:1",
             "X Offset:0", "Y Offset:0", "Content:"]
    for n in range(1, pages + 1):
        lines += ["!100", "{%d" % n, "[1,1:0,0:100,100,0", "]", "}%d" % n]
    lines += ["Postamble:", "Count:%d" % pages, "Post scriptum:"]
    with gzip.open(path, "wb") as f:
        f.write(("\n".join(lines) + "\n").encode("ascii"))
    if ns is not None:
        os.utime(path, ns=(ns, ns))
    return path


ROWS = []


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


def kick(v):
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()


def settle(v, until, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        kick(v)
        time.sleep(0.002)
    sublime.drain()
    return until()


def pump(v, seconds):
    settle(v, lambda: False, timeout=seconds)


# ----------------------------------------------------------------------
# The fake Sublime: a window, its panel, its keymap
# ----------------------------------------------------------------------

class FakePanel(BufferView):
    """The output panel `Find All (PdfPane)`, as R1-R6 and RT3 measured it."""

    def __init__(self, window):
        BufferView.__init__(self)
        sublime._made.remove(self)          # not in any window's views
        self._window = window
        self.regions = {}                   # key -> [(a, b)]
        self.region_args = {}               # key -> (scope, icon, flags)
        self.phantom_info = {}              # id -> (key, content, layout, nav)
        self.syntax = None
        self.panel_status = {}              # set_status on the panel: unseen
        self.undo_clears = 0
        self.writes = 0
        self.top = 0                        # the first visible line
        self.height = 5                     # lines visible (R6: 4-5 rows)

    def element(self): return "output:output"
    def sheet_id(self): return 0
    def sheet(self): return None

    def set_status(self, key, value):
        self.panel_status[key] = value      # R3: never shown

    def erase_status(self, key):
        self.panel_status.pop(key, None)

    def assign_syntax(self, path): self.syntax = path

    def clear_undo_stack(self):
        self.undo_clears += 1
        del self.edits[:]

    def window_to_text(self, xy):
        """A press's text point. The fake's events carry it as x (and y 0):
        a row's text has no pixels here."""
        return int(xy[0])

    def rowcol(self, point):
        return (self.text.count("\n", 0, point),
                point - (self.text.rfind("\n", 0, point) + 1))

    def visible_region(self):
        starts = self.line_starts()
        first = min(self.top, len(starts) - 1)
        last = min(self.top + self.height, len(starts) - 1)
        end = starts[last] if last + 1 < len(starts) or self.top + \
            self.height < len(starts) else len(self.text)
        return sublime.Region(starts[first], max(starts[first], end - 1))

    # -- regions, phantoms

    def add_regions(self, key, regions, scope="", icon="", flags=0):
        self.regions[key] = [(r.begin(), r.end()) for r in regions]
        self.region_args[key] = (scope, icon, flags)
        if key.startswith(M.LINKS_PREFIX):
            self.link_adds = getattr(self, "link_adds", 0) + 1

    def get_regions(self, key):
        return [sublime.Region(a, b) for a, b in self.regions.get(key, [])]

    def erase_regions(self, key):
        if key.startswith(M.LINKS_PREFIX) and key in self.regions:
            self.link_erases = getattr(self, "link_erases", 0) + 1
        self.regions.pop(key, None)

    def add_phantom(self, key, region, content, layout, on_navigate=None):
        phantom_id = BufferView.add_phantom(self, key, region, content,
                                            layout, on_navigate)
        self.phantom_info[phantom_id] = (key, content, layout, on_navigate)
        return phantom_id

    def erase_phantom_by_id(self, phantom_id):
        BufferView.erase_phantom_by_id(self, phantom_id)
        self.phantom_info.pop(phantom_id, None)

    def erase_phantoms(self, key):
        for phantom_id, info in list(self.phantom_info.items()):
            if info[0] == key:
                self.erase_phantom_by_id(phantom_id)

    def phantoms(self, key=None):
        """(id, point, content, nav) of every phantom of `key`."""
        return [(i, self.phantom_at.get(i), info[1], info[3])
                for i, info in sorted(self.phantom_info.items())
                if key is None or info[0] == key]

    # -- writes: RT3, R5

    def run_command(self, name, args=None):
        if name == "pdf_pane_matches_write":
            self.writes += 1
            if (args or {}).get("edits") is not None:
                self.link_writes = getattr(self, "link_writes", 0) + 1
            P.PdfPaneMatchesWriteCommand(self).run(None, **(args or {}))
            return
        BufferView.run_command(self, name, args)

    def _edit(self, a, b, text, undoable=True):
        size = len(self.text)
        at_end = a == b == size
        kept = {i: p for i, p in self.phantom_at.items() if p == size} \
            if at_end else {}
        regions_before = {k: list(v) for k, v in self.regions.items()}
        BufferView._edit(self, a, b, text, undoable)
        self.phantom_at.update(kept)
        delta = len(text) - (b - a)

        def moved(point):
            if at_end:
                return point            # R5: at size() it stays put
            if point <= a:
                return point
            if point >= b:
                return point + delta
            return a
        self.regions = {k: [(moved(x), moved(y)) for x, y in v]
                        for k, v in regions_before.items()}
        # RT3: one selection event per API insert, inside the write, the
        # caret reported unchanged.
        listener.on_selection_modified(self)

    def press(self, line):
        """The reader moves the caret to `line` (a key, a click): one
        selection event, as ↓ and PageDown gave (R3)."""
        point = self.text_point(line, 0)
        self.selection[:] = [sublime.Region(point)]
        listener.on_selection_modified(self)

    def caret_line(self):
        return self.rowcol(self.selection[-1].b)[0]


def unwrap(view):
    """The fake behind a fresh handle (sublime.Fresh)."""
    if isinstance(view, sublime.Fresh):
        return object.__getattribute__(view, "_target")
    return view


class FakeWindow:
    _next = [70]

    def __init__(self):
        self._id = FakeWindow._next[0]
        FakeWindow._next[0] += 1
        self.groups = {0: []}               # group -> [view]
        self.selected = {0: set()}          # group -> view ids in sight
        self.panels = {}                    # name -> FakePanel
        self.created = []
        self.destroyed = []
        self.panel = None
        self.focused = None
        self.commands = []
        self.opened = []
        self.shows = 0
        self.messages = []                  # Window.status_message, in order
        sublime._windows.append(self)

    def id(self): return self._id

    def status_message(self, text):
        """This window's status message (find-all v3.12 findings 8, 14):
        kept per window, so a check can say which window was told; and on
        the harness's one bar, where the rows that ask what was said look."""
        self.messages.append(text)
        BAR.message(text)

    @property
    def bar(self):
        """The transient line this window shows now: the last one posted
        ("" took it down)."""
        return self.messages[-1] if self.messages else ""

    def add(self, view, group=0, select=True):
        view._window = self
        self.groups.setdefault(group, []).append(view)
        self.selected.setdefault(group, set())
        if select:
            self.selected[group] = {view.id()}
        return view

    def remove(self, view):
        for group, views in self.groups.items():
            if view in views:
                views.remove(view)
                self.selected[group].discard(view.id())

    def views(self, include_transient=False):
        return [sublime.fresh(v) for g in sorted(self.groups)
                for v in self.groups[g]]

    def get_view_index(self, view):
        for group, views in self.groups.items():
            for index, other in enumerate(views):
                if other.id() == view.id():
                    return group, index
        return -1, -1

    def selected_sheets_in_group(self, group):
        return [v.sheet() for v in self.groups.get(group, [])
                if v.id() in self.selected.get(group, set())]

    # The view holding the keyboard, and the TAB in front: measured on 4213,
    # window.active_view() stays the tab in front while a widget -- the
    # find field, the console, the palette, an output panel -- has the
    # focus (memory sublime-phantom-facts, 2026-09-11 and 2026-10-17). Until
    # the attack on X-FIND-NOTARGET's rule (2026-11-30) this fake answered
    # the focused widget, and FT-RESTART passed for the fake's reason.
    _focused = None
    _front = None

    @property
    def focused(self):
        return self._focused

    @focused.setter
    def focused(self, view):
        self._focused = view
        target = unwrap(view)
        if target is not None and not isinstance(target, FakePanel) \
                and target.sheet_id():
            self._front = target

    def active_view(self):
        listed = [v for g in sorted(self.groups) for v in self.groups[g]]
        front = self._front
        if front is not None and any(v.id() == front.id() for v in listed):
            return sublime.fresh(front)
        return sublime.fresh(listed[0]) if listed else None

    def active_panel(self): return self.panel

    def active_sheet(self):
        view = self.active_view()
        return view.sheet() if view is not None and view.sheet_id() else None

    def active_group(self): return 0
    def num_groups(self): return len(self.groups)

    def find_output_panel(self, name):
        panel = self.panels.get(name)
        return sublime.fresh(panel) if panel is not None else None

    def create_output_panel(self, name, unlisted=False):
        self.created.append(name)
        panel = self.panels.get(name)
        if panel is None:
            panel = self.panels[name] = FakePanel(self)
        else:
            # R2: emptied, regions gone, phantoms collapsed to 0, settings
            # and read-only kept, the caret at 0.
            panel.text = ""
            panel._starts = None
            panel.regions = {}
            for phantom_id in panel.phantom_at:
                panel.phantom_at[phantom_id] = 0
            panel.selection[:] = [sublime.Region(0)]
        return sublime.fresh(panel)

    def destroy_output_panel(self, name):
        self.destroyed.append(name)
        panel = self.panels.pop(name, None)
        if panel is not None:
            panel.valid = False
            if self.panel == "output." + name:
                self.panel = None

    def focus_view(self, view):
        target = unwrap(view)
        before = self.focused
        if before is not None and before is not target:
            listener.on_deactivated(sublime.fresh(before))
        self.focused = target
        if not isinstance(target, FakePanel):
            group, _index = self.get_view_index(target)
            if group >= 0 and target.id() not in self.selected[group]:
                self.selected[group] = {target.id()}
        if before is not target:
            listener.on_activated(sublime.fresh(target))

    def run_command(self, name, args=None):
        self.commands.append((name, args))
        if name == "show_panel":
            self.panel = args["panel"]
            self.shows += 1
        elif name == "hide_panel":
            was = self.panel
            self.panel = None
            if was == M.PANEL and isinstance(self.focused, FakePanel):
                # The panel hidden: the keyboard goes back to the view.
                self.focus_view(self.active_view())

    def open_file(self, name, flags=0):
        self.opened.append((name, flags))

    def find_open_file(self, name):
        """The view of the file `name` (Find All's source link asks it
        before open_file, 084 review F1): a PDF tab names no file."""
        for view in self.views():
            if view.file_name() == name:
                return view
        return None

    def show_input_panel(self, caption, initial, done, change, cancel):
        self.panel = "input"
        widget = Widget(self, initial)
        widget.callbacks = (done, change, cancel)
        self.input = widget
        return widget


class Widget:
    """An input panel's view: the prompt's."""
    _next = [600]

    def __init__(self, window, text=""):
        self._window, self.text = window, text
        self._id = Widget._next[0]
        Widget._next[0] += 1
        self._s = sublime._Settings()
        self._s.set("is_widget", True)
        self.selection = [sublime.Region(0, len(text))]

    def id(self): return self._id
    def buffer_id(self): return 10000 + self._id
    def sheet_id(self): return 0
    def sheet(self): return None
    def window(self): return self._window
    def is_valid(self): return True
    def element(self): return "input:input"
    def settings(self): return self._s
    def size(self): return len(self.text)
    def substr(self, region): return self.text[region.begin():region.end()]
    def sel(self): return self.selection
    def file_name(self): return None
    def is_read_only(self): return False
    def is_loading(self): return False


# The keymap: the binding a key reaches, by its contexts.

def _keymap(platform="Linux"):
    path = os.path.join(PKG, "Default (%s).sublime-keymap" % platform)
    text = open(path, encoding="utf-8").read()
    text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    text = re.sub(r",(\s*[\]}])", r"\1", text)
    return json.loads(text)


def keys(view, key, platform="Linux", panel_visible=False):
    """The command `key` runs in `view`: PdfPane's last matching binding
    (the last loaded wins, M7), else "sublime" -- Default's own."""
    found = None
    for binding in _keymap(platform):
        if binding["keys"] != [key]:
            continue
        ok = True
        for context in binding.get("context", []):
            name = context["key"]
            operand = context.get("operand", True)
            if name.startswith("setting."):
                value = view.settings().get(name[len("setting."):])
                ok = (value == operand)
            elif name == "panel_visible":
                ok = (panel_visible == operand)
            elif name in ("panel", "panel_has_focus"):
                ok = False              # never the find panel here
            else:
                answer = listener.on_query_context(
                    view, name, sublime.OP_EQUAL, operand, True)
                ok = bool(answer)
            if not ok:
                break
        if ok:
            found = binding
    return (found["command"], found.get("args")) if found else ("sublime",
                                                                  None)


# ----------------------------------------------------------------------
# PDF tabs
# ----------------------------------------------------------------------

class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 600.0, 800.0
        # An upright page at the MediaBox's corner (renderer.PageBox's
        # fields a SyncTeX probe point reads, S11).
        self.rot, self.ox_pt, self.oy_pt = 0, 0.0, 0.0


class FakeBackend:
    """listing_probe's: `needles` page -> how many times it says needle."""
    name = "mupdf"
    supports_stext = True
    supports_invert = True
    supports_outline = True
    supports_annotations = True
    supports_links = True
    supports_pictures = False
    speed_factor = 1.0

    def __init__(self, needles=None, delay=0.001):
        self.needles = dict(needles or {})
        self.delay = delay
        self.reads = []
        self.renders = 0

    def xml_pages(self):
        return [p for form, first, last in self.reads if form == "xml"
                for p in range(first, last + 1)]

    def stext(self, path, pages, form="json", page_count=None,
              password=None):
        first, last = pages[0] - 1, pages[-1] - 1
        self.reads.append((form, first, last))
        time.sleep(self.delay)
        if form == "json":
            return '{"pages":[%s]}' % ",".join(self._json(p - 1)
                                               for p in pages)
        out = []
        for p in pages:
            text = self._text(p - 1)
            chars = "".join('<char quad="%d 0 %d 0 %d 12 %d 12" c="%s"/>'
                            % (i * 6, i * 6 + 6, i * 6, i * 6 + 6,
                               html.escape(c, quote=True))
                            for i, c in enumerate(text))
            out.append('<page id="page%d" width="600" height="800"><block>'
                       '<line>%s</line></block></page>' % (p, chars))
        return "<document>%s</document>" % "".join(out)

    def _text(self, page):
        n = self.needles.get(page, 0)
        return " ".join(["needle"] * n + ["hay"]) if n else "hay"

    def _json(self, page):
        return ('{"blocks":[{"type":"text","bbox":{"x":0,"y":0,"w":10,'
                '"h":10},"lines":[{"bbox":{"x":0,"y":0,"w":10,"h":10},'
                '"text":"%s"}]}]}' % self._text(page))

    def render(self, *a, **k):
        self.renders += 1
        raise RuntimeError("no renders here")

    def links(self, path, password=None):
        return []

    def annotations(self, path, password=None):
        return []

    def outline(self, path, password=None):
        return []


class GeometryBackend(FakeBackend):
    """The backend, with the geometry a reload or a load reads
    (Viewer._read_geometry): `n` pages of 600 x 800 pt."""

    def __init__(self, needles=None, n=12, delay=0.001):
        FakeBackend.__init__(self, needles, delay)
        self.n = n

    def geometry(self, path, password=None, progress=None):
        return [R.PageBox(600, 800) for _ in range(self.n)]


class PdfTab(BufferView):
    def file_name(self): return None
    def set_scratch(self, flag): pass
    # A real View has it, and a real attach (prepare_view) calls it: a fake
    # without it failed the attach of a hand-over silently, and a row
    # passed through that gap (triage 032, tab_probe CS2).
    def retarget(self, path): pass

    def get_regions(self, key):
        """A PDF tab holds none of Find All's regions; a real View answers
        [] for a key it has none of (a leftover fake given the results
        tab's setting, L28, is erased by key at a restore)."""
        return []

    def set_viewport_position(self, p, animate=True):
        """A view covered by another tab of its group does not move: what a
        preview may never do to it (C28), and what Enter must not rely on
        (review 3's r07: it brings the view forward first)."""
        window = self._window
        if isinstance(window, FakeWindow) and \
                window.get_view_index(self)[0] >= 0 and not M._in_sight(self):
            return
        BufferView.set_viewport_position(self, p, animate)
    def assign_syntax(self, syntax): pass

    def clone(self):
        return PdfTab(self.store)

    def run_command(self, name, args=None):
        self.commands = getattr(self, "commands", [])
        self.commands.append((name, args))
        if name in RECORDED:
            return                      # a find key's command: recorded
        return BufferView.run_command(self, name, args)


RECORDED = {"pdf_pane_find", "pdf_pane_find_next", "pdf_pane_find_first"}


def pdf_view(name):
    """A PDF tab's view, keyed to a file `name` in the probe's folder (made
    once, with a fixed date), no Viewer yet: (view, path)."""
    view = PdfTab()
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_view", True)
    path = os.path.join(TMP, name)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(b"%PDF-1.4 the fake backend reads nothing here\n%%EOF\n")
        os.utime(path, (1731593520, 1731593520))    # 14 Nov 2024 14:12 UTC
    view.settings().set("pdf_pane_path", path)
    return view, path


def fake_tab(window, n_pages, backend, name="fake doc.pdf", group=0,
             select=True):
    view, path = pdf_view(name)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.layout = Layout([Box() for _ in range(n_pages)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    view.extent = (800.0, v.layout.total_height())
    v.write_buffer()
    v._claim(os.stat(path))
    window.add(view, group, select)
    v.tab_place.goto(1, remember=False)
    v.sync_wanted()
    return view, v


def new_version(v):
    """The PDF rewritten (its mtime a minute on) and claimed, as a reload's
    _claim does: the Viewer's file is another version, and its poll would
    see nothing moving."""
    st = os.stat(v.path)
    os.utime(v.path, ns=(st.st_mtime_ns + 60 * 10 ** 9,
                         st.st_mtime_ns + 60 * 10 ** 9))
    v._claim(os.stat(v.path))


def clone_of(window, view, group=0, select=True):
    """A Split View clone whose rows lay out as the tab's Layout."""
    clone = view.clone()
    clone.extent = view.extent
    offsets = V.for_view(view).layout.offsets()
    clone.row_tops = lambda row: offsets[min(row, len(offsets) - 1)]
    window.add(clone, group, select)
    return clone


def done_closing(*viewers):
    for v in viewers:
        try:
            v.close()
        except Exception:
            pass


class Scene:
    """A window with one PDF tab whose pages say "needle" `needles` times,
    the find field holding `query`, and Find All pressed (act)."""

    def __init__(self, needles=None, n_pages=12, query="needle",
                 flags=pdftext.PLAIN, press=True, window=None,
                 sidecar=False):
        self.window = window or FakeWindow()
        self.backend = FakeBackend(needles if needles is not None
                                   else {1: 2, 3: 1, 5: 3, 8: 1})
        self.view, self.v = fake_tab(self.window, n_pages, self.backend)
        self.query = query
        # `sidecar`: SyncTeX data and the tool from the start, so the list
        # has a link column (8.2), its lookups answered on demand (look).
        self.look = Lookups(self.v).install() if sidecar else None
        F._state(self.window).options = flags
        self.focus(self.view)
        if press:
            self.find_all()

    def focus(self, view):
        self.window.focus_view(view)

    def find_all(self, query=None):
        if query is not None:
            self.query = query
        F.act(self.window, "all")
        settle(self.v, lambda: not F._state(self.window).queue
               and not F._state(self.window).drain_armed, 5)
        settle(self.v, self.finished, 20)

    def lst(self):
        return M._LISTS.get(self.window.id())

    def panel(self):
        return self.window.panels.get(M.NAME)

    def finished(self):
        lst = self.lst()
        return lst is not None and lst.status is not None and \
            lst.status.state in (listing.DONE, listing.CAPPED)

    def close(self):
        lst = self.lst()
        if lst is not None:
            lst.retire(destroy=True)
        if self.look is not None:
            V.synctex_tool = REAL_TOOL
        done_closing(self.v)
        # A closed tab leaves its window's views (a later lookup by path,
        # find_view, must not meet it).
        self.window.remove(self.view)


_FIELD = {}
F.field_query = lambda window: _FIELD.get(window.id(), Scene.current)
F.field_text = lambda window: _FIELD.get(window.id(), Scene.current)
F._ensure_suffix = lambda *a: None
Scene.current = "needle"


def field(window, query):
    _FIELD[window.id()] = query


def caret_tick():
    """The 0 ms timer a selection event arms: one tick of the editor."""
    sublime.drain()


def rows_text(panel):
    return panel.text.split("\n")


# ----------------------------------------------------------------------
# The rows
# ----------------------------------------------------------------------

@row("L1")
def _():
    """Each route opens the list once; a re-show finds the panel, never
    creates it again, and focuses it. Reverts: create_output_panel on
    re-show (the fake empties the text); focus_view removed."""
    for route in ("act", "palette", "menu"):
        s = Scene(press=False)
        field(s.window, "needle")
        try:
            if route == "act":
                F.act(s.window, "all")
            elif route == "palette":
                P.PdfPaneFindAllCommand(s.view).run(None)
            else:
                widget = Widget(s.window, "needle")
                widget.element = lambda: "find:input"
                s.window.focused = widget
                F.note_active(widget)
                P.PdfPaneMenuFindCommand(widget).run(None, do="all")
            settle(s.v, s.finished, 20)
            panel = s.panel()
            check("L1 %s: the list opened once, shown and focused" % route,
                  s.window.created == [M.NAME] and panel is not None
                  and s.window.panel == M.PANEL
                  and s.window.focused is panel and s.finished(),
                  "created=%s panel=%s focused=%s" % (
                      s.window.created, s.window.panel,
                      type(s.window.focused).__name__))
            text = panel.text
            s.focus(s.view)
            s.window.run_command("hide_panel", {"panel": M.PANEL})
            F.act(s.window, "all")
            sublime.drain()
            check("L1 %s: a re-show finds it, the text intact, focused"
                  % route, s.window.created == [M.NAME]
                  and panel.text == text and s.window.panel == M.PANEL
                  and s.window.focused is panel,
                  "created=%s same=%s" % (s.window.created,
                                          panel.text == text))
        finally:
            field(s.window, "needle")
            s.close()


@row("L-NOTARGET")
def _():
    """X-FINDALL-NOTARGET: Find All run on a PdfPane tab that is not its
    window's find target -- a key of his own bound to pdf_pane_find_all, or
    the console's view.run_command, on a tab with a code tab in front --
    listed nothing and said the tab's page line. It names its tab as Find,
    Find Next and Find All Under do, and the list opens. (A fresh open no
    longer leaves its tab without a target: FT-REPLACE and the rows after
    it.) Revert: _find_all without findui.note_active."""
    s = Scene(press=False)
    field(s.window, "needle")
    code = BufferView()
    try:
        s.window.add(code)
        s.focus(code)                       # a code tab in front
        before = F.target_of(s.window)
        P.PdfPaneFindAllCommand(s.view).run(None)
        target = F.target_of(s.window)      # before the list takes focus
        settle(s.v, lambda: not F._state(s.window).queue
               and not F._state(s.window).drain_armed, 5)
        settle(s.v, s.finished, 20)
        check("L-NOTARGET the plant: a code tab in front, no target",
              before is None, repr(before))
        check("L-NOTARGET Find All run on the PDF tab: the tab is the "
              "target, the list opened and finished",
              target is not None and target.id() == s.view.id()
              and s.panel() is not None and s.finished(),
              "target=%r panel=%r" % (target, s.panel()))
    finally:
        field(s.window, "needle")
        s.window.remove(code)
        s.close()


# -- X-FIND-NOTARGET's rule: the view in front is the find target from its
# Viewer's birth, and its panel half runs when its layout lands -----------

def opened(window, name="fresh doc.pdf", front=True, group=0, n_pages=12,
           backend=None, on_ready=None):
    """A PDF tab opened as Sublime's own open makes one: the view activated
    first when `front` (on_new_buffer, on_activated, on_load: measured),
    then its Viewer born (attach) and its load started on the read's
    thread, as Viewer.start does. Not landed yet: `landed` waits for it."""
    view, path = pdf_view(name)
    window.add(view, group, select=front)
    if front:
        window.focus_view(view)             # the open's activation
    v = V.Viewer(view, path, backend or GeometryBackend({1: 2, 3: 1},
                                                        n_pages))
    V.VIEWERS[view.id()] = v                # attach: the birth
    v.start(on_ready=on_ready)
    return view, v


def make_active(window):
    """`window` the active window (sublime.active_window(): the stub's
    first)."""
    sublime._windows.remove(window)
    sublime._windows.insert(0, window)


def held_backend(n_pages=12):
    """A backend whose geometry read waits for the gate: the load in flight
    until the row lets it land."""
    gate = threading.Event()

    class Held(GeometryBackend):
        def geometry(self, *a, **k):
            gate.wait(10)
            return GeometryBackend.geometry(self, *a, **k)
    return Held({1: 2, 3: 1}, n_pages), gate


def finds(window):
    """How many times the find panel was shown in `window`."""
    return sum(1 for name, args in window.commands
               if name == "show_panel" and (args or {}).get("panel") == "find")


def spy_focus(window):
    """Every focus_view `window` is asked for, by view id."""
    calls = []
    real = window.focus_view

    def focus_view(view):
        calls.append(unwrap(view).id())
        real(view)
    window.focus_view = focus_view
    return calls


def code_in_front(window, panel=None):
    """A code tab focused in `window`, and `panel` up over it."""
    code = BufferView()
    window.add(code)
    window.focus_view(code)
    window.panel = panel
    return code


def landed(v):
    """The load landed: Viewer._loaded ran on the UI thread."""
    return settle(v, lambda: v.layout is not None, 10)


def find_widget(window, element="find:input"):
    """A find-family panel's input, focused (no on_activated changes the
    target for a widget)."""
    widget = Widget(window, "needle")
    widget.element = lambda: element
    window.focus_view(widget)
    return widget


def find_routes(window, view):
    """What each find-menu route over `view` turns into: Replace... (the
    window hook's show_panel), Quick Find and Quick Add Next (the text
    hook, in the tab), Quick Find All from the field and Replace All from
    the replace panel's input (the window hook, the widget focused). None:
    left to Sublime."""
    routes = {}
    routes["replace"] = listener.on_window_command(
        window, "show_panel", {"panel": "replace"})
    routes["find_under"] = listener.on_text_command(view, "find_under", {})
    routes["find_under_expand"] = listener.on_text_command(
        view, "find_under_expand", {})
    back = unwrap(window.active_view())
    find_widget(window)
    routes["find_all_under"] = listener.on_window_command(
        window, "find_all_under", {})
    find_widget(window, "replace:input:find")
    routes["replace_all"] = listener.on_window_command(
        window, "replace_all", {})
    window.focus_view(back)
    return routes


ANSWERED = {"replace": "pdf_pane_no_replace",
            "find_under": "pdf_pane_find_unsupported",
            "find_under_expand": "pdf_pane_find_unsupported",
            "find_all_under": "pdf_pane_find_first_window",
            "replace_all": "pdf_pane_find_unsupported_window"}


def answered(routes):
    """Every route answered by PdfPane's own command: [] when all are."""
    return [name for name, command in ANSWERED.items()
            if (routes.get(name) or (None,))[0] != command]


@row("FT-REPLACE")
def _():
    """F4: a tab activated before its Viewer existed, as every activating
    open does, then loaded: Replace... (ctrl+h) goes to PdfPane's handler,
    which opens the find panel and says NOTHING_TO_REPLACE -- not to
    Sublime's replace panel. Revert: note_active recording None for a view
    with no Viewer (900fb23's line)."""
    window = FakeWindow()
    view, v = opened(window)
    try:
        ok = landed(v)
        routed = listener.on_window_command(
            window, "show_panel", {"panel": "replace"})
        if routed is not None:
            P.PdfPaneNoReplaceCommand(window).run(**routed[1])
        check("FT-REPLACE the load landed", ok)
        check("FT-REPLACE Replace... over a fresh tab: PdfPane's handler, "
              "the find panel, the reader told",
              routed == ("pdf_pane_no_replace", {})
              and ("show_panel", {"panel": "find", "reverse": False})
              in window.commands
              and view._st.get(V.FIND_STATUS_KEY) == P.NOTHING_TO_REPLACE,
              "routed=%r commands=%r status=%r" % (
                  routed, window.commands, view._st.get(V.FIND_STATUS_KEY)))
    finally:
        done_closing(v)
        window.remove(view)


@row("FT-QUICK")
def _():
    """F4's other rows over the same fresh, loaded tab: Quick Find
    (find_under, ctrl+f3), Quick Add Next (find_under_expand, ctrl+d) --
    the text hook, the tab focused -- Quick Find All from the field and
    Replace All from the replace panel's input -- the window hook -- each
    answered by PdfPane. Revert: as FT-REPLACE."""
    window = FakeWindow()
    view, v = opened(window)
    try:
        landed(v)
        routes = find_routes(window, view)
        check("FT-QUICK every find-menu route over a fresh tab is "
              "PdfPane's", answered(routes) == [], repr(routes))
    finally:
        done_closing(v)
        window.remove(view)


@row("FT-LOADING")
def _():
    """The same routes while the fresh tab still loads -- its Viewer born,
    no layout: each answered by PdfPane's command (the routing; red on
    900fb23). Its replace answer, run, opens no panel and says
    NOTHING_TO_REPLACE (a pin of the handler, green on 900fb23 too).
    Revert: as FT-REPLACE."""
    window = FakeWindow()
    gate = threading.Event()

    class Held(GeometryBackend):
        def geometry(self, *a, **k):
            gate.wait(10)               # the read in flight
            return GeometryBackend.geometry(self, *a, **k)

    view, v = opened(window, backend=Held({1: 2, 3: 1}))
    try:
        routes = find_routes(window, view)
        loading = v.layout is None
        check("FT-LOADING the plant: still loading", loading)
        check("FT-LOADING every route over a loading fresh tab is PdfPane's",
              answered(routes) == [], repr(routes))
        P.PdfPaneNoReplaceCommand(window).run()
        check("FT-LOADING its replace answer opens no panel and says "
              "NOTHING_TO_REPLACE",
              not any(name == "show_panel" for name, _a in window.commands)
              and view._st.get(V.FIND_STATUS_KEY) == P.NOTHING_TO_REPLACE,
              "commands=%r status=%r" % (window.commands,
                                         view._st.get(V.FIND_STATUS_KEY)))
    finally:
        gate.set()
        landed(v)
        done_closing(v)
        window.remove(view)


@row("FT-BEHIND")
def _():
    """A fresh tab opened behind another PdfPane tab (no activation: a
    shift-click open activates nothing) loads: the tab in front stays the
    target, and the routes stay its. Behind a code tab: no target at all.
    Plant (no revert can show it, 900fb23 holds it too): viewer_ready
    making every loaded view its window's target -- red."""
    s = Scene(press=False)
    behind, v2 = opened(s.window, "behind.pdf", front=False)
    code = BufferView()
    behind2, v3 = None, None
    try:
        landed(v2)
        target = F.target_of(s.window)
        check("FT-BEHIND a tab loaded behind the target: the target stays "
              "the tab in front",
              target is not None and target.id() == s.view.id(),
              repr(target))
        s.window.add(code)
        s.focus(code)
        behind2, v3 = opened(s.window, "behind code.pdf", front=False)
        landed(v3)
        check("FT-BEHIND a tab loaded behind a code tab: no target",
              F.target_of(s.window) is None, repr(F.target_of(s.window)))
    finally:
        done_closing(v2)
        s.window.remove(behind)
        if v3 is not None:
            done_closing(v3)
            s.window.remove(behind2)
        s.window.remove(code)
        s.close()


@row("FT-CLONE")
def _():
    """A clone of a loading tab, activated in another group before the
    tab's layout landed: at the landing the clone -- the view in front --
    is the target, not the tab. Revert: as FT-REPLACE."""
    window = FakeWindow()
    view, v = opened(window)
    clone = view.clone()
    window.add(clone, 1)
    window.focus_view(clone)
    try:
        landed(v)
        target = F.target_of(window)
        check("FT-CLONE the clone in front is the target at the landing",
              target is not None and target.id() == clone.id(),
              repr(target))
    finally:
        done_closing(v)
        window.remove(clone)
        window.remove(view)


@row("FT-WINDOWS")
def _():
    """Two windows: W2 opens a fresh tab while W1's tab is W1's target. W2's
    tab is W2's target; W1 keeps its own. Revert: as FT-REPLACE."""
    s = Scene(press=False)
    w2 = FakeWindow()
    view, v = opened(w2, "second window.pdf")
    try:
        landed(v)
        one, two = F.target_of(s.window), F.target_of(w2)
        check("FT-WINDOWS each window's own tab is its target",
              one is not None and one.id() == s.view.id()
              and two is not None and two.id() == view.id(),
              repr((one, two)))
    finally:
        done_closing(v)
        w2.remove(view)
        s.close()


@row("FT-RESTART")
def _():
    """A window findui has no record of -- a restart or a plugin reload:
    the restored tab in front saw no activation of this generation -- takes
    its active view as the record when a Viewer lands, so a restored tab
    is the target; a tab behind it, landing first, does not take it.
    Revert: viewer_ready without the record from active_view()."""
    window = FakeWindow()
    front, v1 = opened(window, "restored front.pdf", front=False)
    behind, v2 = opened(window, "restored behind.pdf", front=False)
    window.focused = front                  # restored in front, unheard
    F.forget_window(window)
    try:
        landed(v2)
        early = F.target_of(window)
        landed(v1)
        target = F.target_of(window)
        check("FT-RESTART the tab behind, landing first, is not the target",
              early is None or early.id() == front.id(), repr(early))
        check("FT-RESTART the restored tab in front is the target",
              target is not None and target.id() == front.id(),
              repr(target))
    finally:
        done_closing(v1, v2)
        window.remove(front)
        window.remove(behind)


@row("FT-SWAP")
def _():
    """The panel's half at the landing: Sublime's replace panel up over a
    code tab when a fresh PDF opens in front of it is swapped for the find
    panel once the load lands (pdf_pane_no_replace, "swapped"), as for a
    tab activated with it up -- before the landing there is no layout, so
    the swap waits. Revert: viewer_ready not called from _loaded."""
    window = FakeWindow()
    make_active(window)
    code = BufferView()
    window.add(code)
    window.focus_view(code)
    window.panel = "replace"
    view, v = opened(window)
    try:
        landed(v)
        sublime.drain()
        check("FT-SWAP the replace panel up at the landing is swapped",
              ("pdf_pane_no_replace", {"swapped": "replace"})
              in window.commands, repr(window.commands))
    finally:
        done_closing(v)
        window.remove(view)
        window.remove(code)


@row("FT-FORWARD")
def _():
    """A forward search into a PDF not open yet, the find panel up over the
    .tex: the PDF opens in front, loads, and its on_ready refocuses the .tex
    (PdfPaneForwardSearchCommand's keep_focus). Whether on_activated comes
    inside focus_view is unmeasured, so both arms: inside, and a tick later.
    The landing's half runs a tick after _loaded and asks then who is in
    front: the .tex, so nothing is shown and nothing focuses the PDF.
    Revert: the half run inside viewer_ready (no tick) -- the deferred arm
    red."""
    for arm in ("inside", "deferred"):
        window = FakeWindow()
        make_active(window)
        tex = code_in_front(window, "find")
        field(window, "needle")

        def refocus(window=window, tex=tex, arm=arm):
            if arm == "inside":
                window.focus_view(tex)
            else:
                window.focused = tex
                sublime.set_timeout(lambda: listener.on_activated(tex), 0)

        view, v = opened(window, "forward %s.pdf" % arm, on_ready=refocus)
        calls = spy_focus(window)
        shows = finds(window)
        try:
            landed(v)
            for _i in range(5):
                sublime.drain()
            check("FT-FORWARD (%s): the .tex keeps the keyboard, no find "
                  "panel re-shown over the PDF" % arm,
                  view.id() not in calls and finds(window) == shows
                  and unwrap(window.focused) is tex,
                  repr((calls, finds(window) - shows, window.focused)))
        finally:
            done_closing(v)
            window.remove(view)
            window.remove(tex)


@row("FT-PREVIEW")
def _():
    """A side-bar preview of a PDF (a semi-transient sheet, which fires
    on_activated: pwfocus 2026-10-31) landing with the find panel up: the
    side bar may hold the keyboard (unmeasured), so the half is owed --
    nothing shown, nothing focused -- and the preview's own activation pays
    it. Revert: _may_land without the preview test."""
    window = FakeWindow()
    make_active(window)
    code = code_in_front(window, "find")
    field(window, "needle")
    backend, gate = held_backend()
    view, v = opened(window, "preview.pdf", backend=backend)
    real_sheet = view.sheet()
    view.sheet = lambda: types.SimpleNamespace(
        id=real_sheet.id, view=lambda: view, is_transient=lambda: False,
        is_semi_transient=lambda: True)
    calls = spy_focus(window)
    shows = finds(window)
    try:
        gate.set()
        landed(v)
        for _i in range(5):
            sublime.drain()
        owed = (finds(window) - shows, list(calls))
        listener.on_activated(view)             # the preview activated again
        for _i in range(5):
            sublime.drain()
        check("FT-PREVIEW a preview's landing owes the half (nothing shown or "
              "focused); its activation pays it",
              owed == (0, []) and finds(window) == shows + 1,
              repr((owed, finds(window) - shows)))
    finally:
        gate.set()
        done_closing(v)
        window.remove(view)
        window.remove(code)


# -- the attack on the rule's effects (2026-11-30, attack-effects.md) --------

@row("E-COST")
def _():
    """The find panel up at a fresh open: the landing makes exactly one line
    change (the suffix), one show_panel and one calibration, as a tab switch
    away and back does (12 and 400 pages). Revert: viewer_ready a no-op
    (no landing at all: 0, red)."""
    for n_pages in (12, 400):
        window = FakeWindow()
        make_active(window)
        code = code_in_front(window, "find")
        field(window, "needle")
        view, v = opened(window, "cost %d.pdf" % n_pages, n_pages=n_pages)
        changes = []
        real_edit = view._edit

        def counting(a, b, text, undoable=True, view=view):
            if view.text[a:b] != text:
                changes.append((a, b))
            return real_edit(a, b, text, undoable)

        view._edit = counting
        at = {}
        real_loaded = v._loaded

        def loaded(*a, **k):
            # Taken as _loaded returns: the page lines are written, the
            # landing's half (a tick later) is not.
            result = real_loaded(*a, **k)
            at["mark"] = (len(changes), finds(window),
                          window.commands.count(("find_next", None)))
            return result

        v._loaded = loaded
        try:
            landed(v)
            for _i in range(5):
                sublime.drain()
            pushed, shows, nexts = at["mark"]
            landing = (len(changes) - pushed, finds(window) - shows,
                       window.commands.count(("find_next", None)) - nexts)
            window.focus_view(code)
            for _i in range(5):
                sublime.drain()
            mid, shows, nexts = (len(changes), finds(window),
                                 window.commands.count(("find_next", None)))
            window.focus_view(view)
            for _i in range(5):
                sublime.drain()
            switch = (len(changes) - mid, finds(window) - shows,
                      window.commands.count(("find_next", None)) - nexts)
            check("E-COST n=%d the landing: one line change, one re-show, one "
                  "calibration -- as a switch back" % n_pages,
                  landing == (1, 1, 1) and switch == (1, 1, 1),
                  repr((landing, switch)))
        finally:
            done_closing(v)
            window.remove(view)
            window.remove(code)


def overlay_case(element, label):
    """The panel up over a code tab, a fresh PDF opened in front of it, an
    overlay opened while it loads (its input a widget; a Goto Anything
    preview fires no event, pwfocus rig 2026-10-31), then the landing; then
    the overlay closed, which activates the tab (RF-OV)."""
    window = FakeWindow()
    make_active(window)
    code = code_in_front(window, "find")
    field(window, "needle")
    backend, gate = held_backend()
    view, v = opened(window, "%s.pdf" % label, backend=backend)
    try:
        sublime.drain()
        overlay = Widget(window, "")
        overlay.element = lambda: element
        window.focus_view(overlay)
        calls = spy_focus(window)
        shows = finds(window)
        gate.set()
        landed(v)
        for _i in range(5):
            sublime.drain()
        at_landing = (finds(window) - shows, list(calls))
        window.focus_view(view)                 # the overlay closed
        for _i in range(5):
            sublime.drain()
        return at_landing, finds(window) - shows
    finally:
        gate.set()
        done_closing(v)
        window.remove(view)
        window.remove(code)


@row("E-OVERLAY")
def _():
    """An overlay -- the command palette, Goto Anything -- holding the
    keyboard at the landing: no find panel shown over it (its show_panel
    would take the keyboard into the field: hue L9c, 4215); owed, and paid
    when the overlay's close activates the tab. Revert: _may_land without
    the focus test."""
    for element, label in (("command_palette:input", "palette"),
                           ("goto_anything:input", "goto")):
        at_landing, after = overlay_case(element, "E-OVERLAY " + label)
        check("E-OVERLAY %s: nothing shown at the landing; the tab's "
              "activation after the overlay pays the half" % label,
              at_landing == (0, []) and after == 1,
              repr((at_landing, after)))


@row("E-FIELD")
def _():
    """X-FIND-LANDTYPING, declared: the find field holding the keyboard at
    the landing (the reader clicked into it, or Find... from the menu,
    during the load) is the one focus that still takes the half -- the
    re-show, the keyboard left in the field. A pin of the declaration."""
    at_landing, _after = overlay_case("find:input", "E-FIELD")
    check("E-FIELD the field focused: the landing re-shows, focusing nothing",
          at_landing == (1, []), repr(at_landing))


@row("E-BGWIN")
def _():
    """A fresh tab in W2 landing while W1 is the active window, W2's find
    panel up: nothing shown or focused in W2; owed, and paid when W2's
    front tab is activated by the switch back (RF-4c). Revert: _may_land
    without the active-window test."""
    w1 = FakeWindow()
    make_active(w1)
    code1 = code_in_front(w1)
    w2 = FakeWindow()
    code2 = code_in_front(w2, "find")
    field(w2, "needle")
    backend, gate = held_backend()
    view, v = opened(w2, "background.pdf", backend=backend)
    make_active(w1)
    calls = spy_focus(w2)
    shows = finds(w2)
    try:
        gate.set()
        landed(v)
        for _i in range(5):
            sublime.drain()
        at_landing = (finds(w2) - shows, list(calls),
                      w2.commands.count(("find_next", None)))
        make_active(w2)
        listener.on_activated(view)             # the switch back
        for _i in range(5):
            sublime.drain()
        check("E-BGWIN nothing in a background window at the landing; the "
              "switch back pays the half",
              at_landing == (0, [], 0) and finds(w2) == shows + 1,
              repr((at_landing, finds(w2) - shows)))
    finally:
        gate.set()
        done_closing(v)
        w2.remove(view)
        w2.remove(code2)
        w1.remove(code1)
        make_active(w1)


@row("E-RESTART")
def _():
    """Three windows with no record (a restart's or a plugin reload's), three
    PDF tabs each, the find panel up in each, the tabs behind landing first:
    each window's front tab is its target; no window is shown, calibrated or
    focused (the take is a record only); the active window's front tab,
    activated, pays its half once. Revert: the take acting."""
    windows, tabs, gates = [], [], []
    for w in range(3):
        window = FakeWindow()
        windows.append(window)
        window.panel = "find"
        field(window, "needle")
        for t in range(3):
            backend, gate = held_backend()
            gates.append(gate)
            view, v = opened(window, "restored w%d t%d.pdf" % (w, t),
                             front=False, backend=backend)
            tabs.append((window, view, v))
        window.focused = tabs[-3][1]            # the first tab in front
        F.forget_window(window)
    make_active(windows[0])
    calls = [spy_focus(w) for w in windows]
    try:
        for gate in reversed(gates):
            gate.set()
        for window, view, v in tabs:
            landed(v)
        for _i in range(8):
            sublime.drain()
        quiet = [(finds(w), w.commands.count(("find_next", None)), len(c))
                 for w, c in zip(windows, calls)]
        fronts = [F.target_of(w) for w in windows]
        listener.on_activated(tabs[0][1])       # the reader's click, W1
        for _i in range(5):
            sublime.drain()
        check("E-RESTART every window's front tab the target, nothing shown, "
              "calibrated or focused; one paid half at the front tab's "
              "activation",
              quiet == [(0, 0, 0)] * 3
              and all(f is not None and f.id() == tabs[3 * i][1].id()
                      for i, f in enumerate(fronts))
              and finds(windows[0]) == 1
              and finds(windows[1]) == finds(windows[2]) == 0,
              repr((quiet, [getattr(f, "id", lambda: None)() for f in fronts],
                    [finds(w) for w in windows])))
    finally:
        for gate in gates:
            gate.set()
        for window, view, v in tabs:
            done_closing(v)
            window.remove(view)


class AskedOwnLine:
    """Every line a press handed viewer.post_unless_shown, while it is in
    use: the press reached the tab's own line, whether or not the bar
    needed the copy (072)."""

    def __enter__(self):
        self.asked, self.real = [], V.post_unless_shown

        def spy(key, line):
            self.asked.append(line)
            return self.real(key, line)
        V.post_unless_shown = spy
        return self

    def __exit__(self, *exc):
        V.post_unless_shown = self.real
        return False


def told_by_key(view, words, said, asked):
    """The press reached the tab's own line `words` (`asked`), the tab in
    front shows it on its own key, and no copy of it was posted: a tab's
    own line is copied to the bar only where its key is unseen (072, his
    "fix it", 2026-12-01; viewer.post_unless_shown)."""
    front = V.front_view(sublime.active_window())
    return (any(words in line for line in asked)
            and front is not None and front.id() == view.id()
            and any(words in text for text in BAR.keyed(view).values())
            and not any(words in m for m in said))


@row("E-ENTER")
def _():
    """Enter in the find field while the fresh tab loads, the panel up from
    before: act takes it (the target is the loading tab) and the reader is
    told the tab's loading line, never silence (attack-lines L3). On 900fb23
    it went to Sublime's find_next over blank lines. Revert: _perform
    without say_not_ready."""
    window = FakeWindow()
    make_active(window)
    code = code_in_front(window, "find")
    field(window, "needle")
    backend, gate = held_backend()
    view, v = opened(window, "enter while loading.pdf", backend=backend)
    try:
        widget = find_widget(window)
        mark = len(BAR.messages)
        with AskedOwnLine() as own:
            P.PdfPaneFindStepCommand(widget).run(None, forward=True)
            for _i in range(5):
                sublime.drain()
        said = BAR.messages[mark:]
        check("E-ENTER enter in the field during the load: the loading "
              "line on the tab's key, no copy of it",
              told_by_key(view, "loading enter while loading.pdf", said,
                          own.asked),
              repr((said, own.asked, BAR.keyed(view))))
    finally:
        gate.set()
        landed(v)
        done_closing(v)
        window.remove(view)
        window.remove(code)


@row("E-RELOADFIELD")
def _():
    """A plugin reload while the find panel is up over a PDF tab and the
    keyboard is in the find field: findui's records restart; Sublime's
    synthesized activation names window.active_view(), the TAB (4213,
    measured); rebuild_views attaches the tab (V._rebuild_one, attach
    restored=True) and its real load lands. The keyboard stays in the
    field: the landing owes. Revert: viewer_ready ignoring `restored`."""
    window = FakeWindow()
    window.project_data = lambda: None          # prepare_view's scheme asks
    make_active(window)
    window.panel = "find"
    field(window, "needle")
    view, path = pdf_view("reloaded.pdf")
    window.add(view)
    window.focus_view(view)
    widget = find_widget(window)                # typing in the field
    F.forget_window(window)                     # the reload
    listener.on_activated(window.active_view())  # synthesized: the tab
    held = V._backend
    V._backend = GeometryBackend({1: 2, 3: 1})
    calls = spy_focus(window)
    shows = finds(window)
    v = None
    try:
        V._rebuild_one(view)
        v = V.VIEWERS.get(view.id())
        ok = v is not None and landed(v)
        for _i in range(5):
            sublime.drain()
        check("E-RELOADFIELD the reload's landing leaves the keyboard in the "
              "field: no focus_view, no re-show",
              ok and calls == [] and finds(window) == shows
              and unwrap(window.focused) is widget,
              repr((ok, calls, finds(window) - shows, window.focused)))
    finally:
        V._backend = held
        if v is not None:
            done_closing(v)
        V.VIEWERS.pop(view.id(), None)
        window.remove(view)


# -- the attack on the rule's lines (2026-11-30, attack-lines.md) ------------

@row("AL-PRESSES")
def _():
    """The field's presses over a loading target say the tab's loading line:
    alt+f3 from the field (the window hook's find_first, no view), the
    field menu's Find next and Find All -- the last never "nothing loaded",
    the line the palette's Find All says there too (_find_all, review round
    2). Reverts: _find_first without the target's line; _perform without
    say_not_ready."""
    window = FakeWindow()
    make_active(window)
    code = code_in_front(window, "find")
    field(window, "needle")
    backend, gate = held_backend()
    view, v = opened(window, "presses loading.pdf", backend=backend)
    line = "loading presses loading.pdf"
    try:
        widget = find_widget(window)
        said, asked = {}, {}
        mark = len(BAR.messages)
        with AskedOwnLine() as own:
            routed = listener.on_window_command(window, "find_all_under", {})
            if routed is not None \
                    and routed[0] == "pdf_pane_find_first_window":
                P.PdfPaneFindFirstWindowCommand(window).run()
            sublime.drain()
        said["alt+f3"], asked["alt+f3"] = BAR.messages[mark:], own.asked
        menu = P.PdfPaneMenuFindCommand(widget)
        for do in ("next", "all"):
            mark = len(BAR.messages)
            with AskedOwnLine() as own:
                menu.run(None, do=do)
                for _i in range(3):
                    sublime.drain()
            said["menu " + do] = BAR.messages[mark:]
            asked["menu " + do] = own.asked
        mark = len(BAR.messages)
        with AskedOwnLine() as own:
            P._find_all(window, view)
            sublime.drain()
        said["palette all"] = BAR.messages[mark:]
        asked["palette all"] = own.asked
        check("AL-PRESSES every press from the field: the loading line on "
              "the tab's key, no copy of it, none 'nothing loaded'",
              all(told_by_key(view, line, said[press], asked[press])
                  for press in said)
              and not any("nothing loaded" in m for lines in said.values()
                          for m in lines),
              repr((said, asked, BAR.keyed(view))))
    finally:
        gate.set()
        landed(v)
        done_closing(v)
        window.remove(view)
        window.remove(code)


@row("AL-REPLACEUP")
def _():
    """X-REPLACE-INPUTS' second exception, declared: the replace panel up
    over a code tab when a big PDF opens in front stays up over the loading
    tab, which has a Viewer, until its landing swaps it; Replace All in its
    input meanwhile is PdfPane's refusal -- the one live route to that net.
    A pin of the declaration."""
    window = FakeWindow()
    make_active(window)
    code = code_in_front(window, "replace")
    backend, gate = held_backend()
    view, v = opened(window, "replace over loading.pdf", backend=backend)
    try:
        sublime.drain()
        up = (window.panel, V.viewer_of(view) is not None, v.layout)
        back = unwrap(window.active_view())
        find_widget(window, "replace:input:find")
        routed = listener.on_window_command(window, "replace_all", {})
        window.focus_view(back)
        gate.set()
        landed(v)
        for _i in range(5):
            sublime.drain()
        check("AL-REPLACEUP the replace panel up over the loading tab, Replace "
              "All refused there, swapped at the landing",
              up == ("replace", True, None)
              and routed == ("pdf_pane_find_unsupported_window",
                             {"what": P._FIND_UNSUPPORTED["replace_all"]})
              and ("pdf_pane_no_replace", {"swapped": "replace"})
              in window.commands, repr((up, routed, window.commands)))
    finally:
        gate.set()
        done_closing(v)
        window.remove(view)
        window.remove(code)


@row("AL-RELOADFOCUS")
def _():
    """A window with no record (a restart's, a reload's background) whose
    find field holds the keyboard, its front tab landing: active_view()
    answers the tab (4213, measured), so the take happens -- the record
    only: the keyboard stays in the field, no focus is invented. Revert:
    the take acting (attack-lines L2 (b))."""
    window = FakeWindow()
    make_active(window)
    backend, gate = held_backend()
    view, v = opened(window, "reload focus.pdf", backend=backend)
    window.panel = "find"
    field(window, "needle")
    widget = find_widget(window)
    F.forget_window(window)
    calls = spy_focus(window)
    try:
        gate.set()
        landed(v)
        for _i in range(5):
            sublime.drain()
        target = F.target_of(window)
        check("AL-RELOADFOCUS the take: the tab the target, the keyboard "
              "still in the field, no focus record",
              target is not None and target.id() == view.id()
              and unwrap(window.focused) is widget and calls == []
              and F._FOCUS.get(window.id()) is None,
              repr((target, window.focused, calls,
                    F._FOCUS.get(window.id()))))
    finally:
        gate.set()
        done_closing(v)
        window.remove(view)


@row("AL-NOHOOK")
def _():
    """X-FIND-NOHOOK's narrowing (attack-lines L2 (a)): a reload's window
    whose front tab has not landed; Find... from the menu reaching no hook
    (the panel up, the field activated); then the landing: the tab IS the
    target -- the take names active_view(), the tab, whatever has the
    focus -- so that corner does not depend on the hook. The take is the
    record only: the field's activation wrote _FOCUS "widget", but the
    take knows nothing of who holds the keyboard, so nothing is re-shown
    (owed). Revert: the take acting -- the re-show runs, red."""
    window = FakeWindow()
    make_active(window)
    backend, gate = held_backend()
    view, v = opened(window, "nohook.pdf", backend=backend)
    F.forget_window(window)
    try:
        window.panel = "find"                   # Find... with no hook
        find_widget(window)                     # the field's activation
        sublime.drain()
        shows = finds(window)
        gate.set()
        landed(v)
        for _i in range(5):
            sublime.drain()
        target = F.target_of(window)
        check("AL-NOHOOK no hook, a reload's window: the landing makes the "
              "tab the target and shows nothing (the take owes)",
              target is not None and target.id() == view.id()
              and finds(window) == shows,
              repr((target, finds(window) - shows)))
    finally:
        gate.set()
        done_closing(v)
        window.remove(view)


@row("FT-REPLACEFIELD")
def _():
    """X-REPLACE-INPUTS' "until its landing" (the review of 90cf5c1, F1):
    the replace (or incremental find) panel up over a code tab, a PDF opened
    in front of it, and the reader clicks into that panel's input during the
    load. At the landing the keyboard is in the very panel the half swaps,
    so the half runs: swapped for the find panel, as ctrl+h there would.
    Revert: _may_land without the "foreign" focus -- owed, the panel left
    up over the laid-out tab."""
    for panel, element in (("replace", "replace:input:find"),
                           ("incremental_find", "incremental_find:input")):
        window = FakeWindow()
        make_active(window)
        code = code_in_front(window, panel)
        backend, gate = held_backend()
        view, v = opened(window, "%s field.pdf" % panel, backend=backend)
        try:
            for _i in range(3):
                sublime.drain()
            find_widget(window, element)        # clicked into its input
            gate.set()
            landed(v)
            for _i in range(5):
                sublime.drain()
            check("FT-REPLACEFIELD (%s): the keyboard in its input at the "
                  "landing -- swapped for the find panel, nothing owed"
                  % panel,
                  ("pdf_pane_no_replace", {"swapped": panel})
                  in window.commands and F._OWED.get(window.id()) is None,
                  repr((window.commands, F._OWED.get(window.id()))))
        finally:
            gate.set()
            done_closing(v)
            window.remove(view)
            window.remove(code)


@row("FT-WINCLOSE")
def _():
    """An owed half whose window closes before it is paid: forget_closed
    (pwfocus's _front) drops every record of the closed window -- known
    through an activation, or only through the take, which writes _ACTIVE
    and _OWED and no _FOCUS (the review of 90cf5c1, F5). Revert:
    forget_closed's known windows from _FOCUS alone -- the take's arm red."""
    for how in ("activation", "take"):
        w1 = FakeWindow()
        make_active(w1)
        code1 = code_in_front(w1)
        w2 = FakeWindow()
        w2.panel = "find"
        field(w2, "needle")
        backend, gate = held_backend()
        view, v = opened(w2, "winclose %s.pdf" % how, backend=backend)
        if how == "take":
            F.forget_window(w2)                 # no activation heard
        make_active(w1)
        try:
            gate.set()
            landed(v)
            for _i in range(5):
                sublime.drain()
            owed = F._OWED.get(w2.id())
            done_closing(v)
            sublime._windows.remove(w2)         # the window closed
            F.forget_closed([w.id() for w in sublime.windows()])
            left = (w2.id() in F._OWED, w2.id() in F._ACTIVE,
                    w2.id() in F._WINDOWS)
            check("FT-WINCLOSE (%s): owed, then no record of the closed "
                  "window left" % how,
                  owed == view.id() and left == (False, False, False),
                  repr((owed, left)))
        finally:
            gate.set()
            done_closing(v)
            if w2 in sublime._windows:
                sublime._windows.remove(w2)
            w1.remove(code1)
            make_active(w1)


@row("L2")
def _():
    """Rows in page, line and offset order, one per match, labels padded to
    one width, each outline exactly its row's match; on a real document,
    verify.pdf's ligatures and accents. Revert: the outline's offset not
    counting the label's padding."""
    path = os.path.join(tempfile.mkdtemp(prefix="a real ", dir=TMP),
                        "verify & \"doc\".pdf")
    # A name with & and ": mutool writes it into its XML unescaped, which
    # master's search reads since b4a6f3b (pdftext.well_formed).
    shutil.copy(VERIFY, path)
    window = FakeWindow()
    view = PdfTab()
    view.extent = (900.0, 60000.0)
    for key in ("pdf_pane", "pdf_pane_view"):
        view.settings().set(key, True)
    view.settings().set("pdf_pane_path", path)
    window.add(view)
    v = V.Viewer(view, path, R.detect_backend("mupdf"))
    V.VIEWERS[view.id()] = v
    v.start()
    try:
        settle(v, lambda: v.layout is not None, 30)
        settle(v, lambda: v.index_state == "complete", 60)
        window.focus_view(view)
        field(window, "fi")
        F.act(window, "all")
        lst = None

        def done():
            current = M._LISTS.get(window.id())
            return current is not None and current.status is not None \
                and current.status.state == listing.DONE
        settle(v, done, 60)
        lst = M._LISTS.get(window.id())
        panel = window.panels[M.NAME]
        lines = rows_text(panel)[2:-1]
        # The outline keys (the page labels' underline has its own keys).
        outlines = [r for key in sorted(
            (k for k in panel.regions if k.startswith(M.REGION_PREFIX)),
            key=lambda k: int(k[len(M.REGION_PREFIX):]))
            for r in panel.regions[key]]
        order = [(r.page, r.ordinal) for r in lst.rows]
        width = len("p. %d:" % v.n_pages())
        widths = {len(line) - len(r.text) for line, r in zip(lines,
                                                            lst.rows)}
        check("L2 real: rows in page and match order, one line each",
              order == sorted(order) and len(lines) == len(lst.rows)
              and len(lst.rows) > 10, "%d rows" % len(lst.rows))
        check("L2 labels padded to one width, the snippet after two "
              "spaces", widths == {width + 2} and all(
                  line == ("p. %d:" % (r.page + 1)).ljust(width) + "  "
                  + r.text for line, r in zip(lines, lst.rows)),
              repr(sorted(widths)))
        good = [panel.text[a:b] == r.text[r.start:r.end] and
                r.text[r.start:r.end].lower().startswith("fi")
                for (a, b), r in zip(outlines, lst.rows)]
        check("L2 each outline is its row's match, as exported",
              len(outlines) == len(lst.rows) and all(good),
              "%d of %d" % (sum(good), len(good)))
        lig = [r for r in lst.rows if "ﬁ" in r.text]
        check("L2 no ligature left in a row (for_export ran)", not lig,
              repr(lig[:1]))
    finally:
        field(window, "needle")
        lst = M._LISTS.get(window.id())
        if lst is not None:
            lst.retire(destroy=True)
        done_closing(v)


def at_row(s, index):
    """The caret onto row `index`, as a key moves it, and the tick."""
    s.panel().press(index + M.List.FIRST_ROW_LINE)
    caret_tick()


@row("L3")
def _():
    """A row change previews: the place scrolls, _previewed is the row's,
    a live list sets the cursor; nothing pushes Back or moves the hidden
    line. Reverts: goto(remember=True); reveal_hit in preview."""
    s = Scene()
    try:
        place = s.v.tab_place
        back = list(place.back)
        host = s.v.host_page
        before = s.view.viewport_position()
        at_row(s, 2)
        lst = s.lst()
        target = lst.rows[2]
        check("L3 a preview scrolls the PDF and marks the row's match",
              s.view.viewport_position() != before
              and s.v._previewed is not None
              and s.v._previewed[1] == target.page
              and s.v._previewed[3] == target.rects,
              repr(s.v._previewed and s.v._previewed[:2]))
        check("L3 a live list's preview sets the cursor",
              s.v.search.cursor == (target.page, target.ordinal),
              repr(s.v.search.cursor))
        check("L3 nothing pushed on Back, the hidden line unmoved",
              place.back == back and s.v.host_page == host,
              "back %d -> %d host %s -> %s" % (len(back), len(place.back),
                                               host, s.v.host_page))
    finally:
        s.close()


@row("L3b")
def _():
    """Escape after previews: the reader's position back exactly, the
    cursor back (same session), the panel hidden. Revert: put_back
    removed."""
    s = Scene()
    try:
        s.view.set_viewport_position((0.0, 1234.0))
        s.v.search.cursor = None
        s.focus(s.panel())
        was = s.view.viewport_position()
        at_row(s, 1)
        at_row(s, 3)
        moved = s.view.viewport_position()
        command, _args = keys(s.panel(), "escape")
        P.PdfPaneMatchesEscapeCommand(s.panel()).run(None)
        check("L3b Escape's binding in the panel is the list's",
              command == "pdf_pane_matches_escape", command)
        check("L3b Escape puts the PDF back exactly", moved != was
              and s.view.viewport_position() == was,
              "%s -> %s -> %s" % (was, moved, s.view.viewport_position()))
        check("L3b the cursor back, the band gone, the panel hidden",
              s.v.search.cursor is None and s.v._previewed is None
              and s.window.panel is None,
              "cursor=%s panel=%s" % (s.v.search.cursor, s.window.panel))
    finally:
        s.close()


@row("L3c")
def _():
    """Enter, keypad Enter and the double-click hook follow: Back returns
    to the anchor, the PDF has the keyboard, F3 goes on from the match.
    Revert: no push_history."""
    for how in ("enter", "keypad_enter", "double-click"):
        s = Scene()
        try:
            s.view.set_viewport_position((0.0, 777.0))
            anchor = s.v.tab_place.reader_anchor()
            s.focus(s.panel())
            at_row(s, 1)
            at_row(s, 2)
            panel = s.panel()
            if how == "double-click":
                instead = listener.on_text_command(
                    sublime.fresh(panel), "drag_select",
                    {"by": "words", "event": {"x": 1, "y": 1}})
                command = instead[0] if instead else None
            else:
                command, _args = keys(panel, how)
            P.PdfPaneMatchesFollowCommand(panel).run(None)
            target = s.lst().rows[2]
            check("L3c %s follows: the PDF has the keyboard" % how,
                  command == "pdf_pane_matches_follow"
                  and s.window.focused is s.view
                  and s.v.search.cursor == (target.page, target.ordinal),
                  "command=%s cursor=%s" % (command, s.v.search.cursor))
            s.v.step_search(1, s.v.tab_place)
            settle(s.v, lambda: s.v._pending_step is None, 5)
            nxt = s.lst().rows[3]
            check("L3c %s: F3 goes on from the match" % how,
                  s.v.search.cursor == (nxt.page, nxt.ordinal),
                  repr(s.v.search.cursor))
            s.v.tab_place.go_back()
            check("L3c %s: Back returns to the anchor" % how,
                  s.v.tab_place.reader_anchor() == anchor,
                  "%s vs %s" % (s.v.tab_place.reader_anchor(), anchor))
        finally:
            s.close()


@row("L3d")
def _():
    """Leaving: (a) the panel's deactivation, (b) a move of the PDF's
    viewport that no preview made. The anchor goes on Back, the band
    stays; after (b) Escape only closes. Revert: (b) not watched."""
    for arm in ("a", "b"):
        s = Scene()
        try:
            s.view.set_viewport_position((0.0, 555.0))
            anchor = s.v.tab_place.reader_anchor()
            s.focus(s.panel())
            at_row(s, 2)
            back = len(s.v.tab_place.back)
            if arm == "a":
                s.focus(s.view)             # a tab switch, a click
            else:
                y = s.view.viewport_position()[1]
                s.view.set_viewport_position((0.0, y + 300.0))   # the wheel
                M.tick()
            check("L3d (%s) leaving: the anchor on Back, the band stays"
                  % arm, len(s.v.tab_place.back) == back + 1
                  and s.v.tab_place.back[-1] == anchor
                  and s.v._previewed is not None,
                  "back %d -> %d" % (back, len(s.v.tab_place.back)))
            if arm == "b":
                where = s.view.viewport_position()
                P.PdfPaneMatchesEscapeCommand(s.panel()).run(None)
                check("L3d (b) then Escape only closes", s.view
                      .viewport_position() == where and s.window.panel
                      is None, "%s" % (s.view.viewport_position(),))
        finally:
            s.close()


@row("L3e")
def _():
    """50 caret moves inside one tick preview once, the last row; an event
    inside the list's own write previews nothing; the re-list's caret
    restore previews nothing. Revert: no busy flag (the next insert's
    synchronous event reports the restored row, RT3)."""
    s = Scene(needles={p: 2 for p in range(40)}, n_pages=40)
    try:
        panel = s.panel()
        calls = []
        real = s.v.preview_hit

        def counted(place, token, row):
            calls.append((row.page, row.ordinal))
            return real(place, token, row)
        s.v.preview_hit = counted
        for index in range(50):
            panel.selection[:] = [sublime.Region(panel.text_point(
                index + 2, 0))]
            listener.on_selection_modified(panel)
        caret_tick()
        last = s.lst().rows[49]
        check("L3e 50 moves in one tick: one preview, the last row",
              calls == [(last.page, last.ordinal)], repr(calls[:3]))
        del calls[:]
        s.lst().list_rows([s.lst().rows[0]._replace(page=39)])
        caret_tick()
        check("L3e an append's own selection event previews nothing",
              calls == [], repr(calls))
        # A re-list: the PDF changed while the panel is shown.
        at_row(s, 30)
        del calls[:]
        keep = s.lst().rows[30]
        new_version(s.v)
        s.v._lists_reclaimed()
        settle(s.v, s.finished, 20)
        caret_tick()
        check("L3e the re-list's caret restore previews nothing",
              calls == [] and s.lst().rows[panel.caret_line() - 2][:2]
              == keep[:2], "calls=%s line=%d" % (calls, panel.caret_line()))
    finally:
        s.close()


@row("L3f")
def _():
    """The caret starts on the blank line under the header; one ↓
    previews the first row (U4). Revert: the caret left at 0."""
    s = Scene()
    try:
        panel = s.panel()
        check("L3f the caret starts on the blank line", panel.caret_line()
              == 1, "line %d" % panel.caret_line())
        panel.press(panel.caret_line() + 1)     # ↓
        caret_tick()
        first = s.lst().rows[0]
        check("L3f one ↓ previews the first row", s.v._previewed is not None
              and s.v._previewed[1] == first.page, repr(s.v._previewed
                                                         and s.v._previewed[:2]))
    finally:
        s.close()


@row("L6")
def _():
    """Poppler: no list, and list_open's own line (no backend text) is the
    one said; a scanned PDF's list says its line. Revert: the backend gate
    removed (a panel opens)."""
    s = Scene(press=False)
    try:
        s.backend.supports_stext = False
        s.backend.name = "poppler"
        BAR.clear()
        F.act(s.window, "all")
        sublime.drain()
        said = BAR.messages[-1] if BAR.messages else None
        check("L6 Poppler: no panel, the backend's line",
              s.panel() is None and said == "PdfPane: the poppler backend "
              "cannot locate text, so search is unavailable", repr(said))
    finally:
        s.close()
    s = Scene(needles={})
    try:
        lst = s.lst()
        check("L6 no match: the list says so, no rows", lst.rows == []
              and lst.status.state == listing.DONE
              and "no match" in lst.status.line, repr(lst.status.line))
        s.v.has_text = False
        s.v._lists_say()
        check("L6 a scanned PDF: its line", lst.status.line == "no text "
              "layer (probably scanned), so it cannot be searched",
              repr(lst.status.line))
    finally:
        s.close()


class _NoThread(object):
    """threading.Thread for a load that is not run: the Viewer stays with
    no layout, as during a load."""
    def __init__(self, *args, **kwargs): pass
    def start(self): pass


def _kept_line(view, path):
    """_kept's other failure, as it writes it."""
    view.set_status("pdfpane_err", (
        "PdfPane: could not open %s -- see the console; "
        "PdfPane: Reload tries again") % os.path.basename(path))


def loading_failures():
    """The three ways a tab with a failure line loads again (review F1):
    unlocked (the password's answer), reloaded (a kept tab), the missing
    file back (Q-ACT)."""
    return (("unlocked", V.say_locked), ("reloaded", _kept_line),
            ("missing back", V.say_missing))


def loading_after(window, failure, label):
    """A keyed tab in `window` with `failure`'s line, then the real
    V.attach() as the password's answer, Reload and Q-ACT run it, its load
    thread not started. (tab, a clone, the Viewer, the old line)."""
    window.project_data = lambda: None
    view = PdfTab()
    for key in ("pdf_pane", "pdf_pane_view"):
        view.settings().set(key, True)
    path = os.path.join(TMP, "%s doc.pdf" % label)
    with open(path, "wb") as f:
        f.write(b"%PDF-1.4 the fake backend reads nothing here\n%%EOF\n")
    view.settings().set("pdf_pane_path", path)
    window.add(view)
    window.focus_view(view)
    failure(view, path)
    old = view.get_status("pdfpane_err")
    saved = V._backend, V._backend_error
    V._backend, V._backend_error = FakeBackend(), None
    real = V.threading.Thread
    V.threading.Thread = _NoThread
    try:
        loading = V.attach(view, "secret", unlockable=False,
                           on_error=V._kept)
    finally:
        V.threading.Thread = real
        V._backend, V._backend_error = saved
    clone = window.add(view.clone())
    window.focus_view(view)
    return view, clone, loading, old


@row("L7")
def _():
    """A locked tab: no list; Find All says what a search there says.
    A tab with no Viewer says what Find says there: the tab's own line
    (L-1), in a clone too; with none, reader_state's. Revert: the line;
    tab_of dropped; say_own_line with no fallback."""
    window = FakeWindow()
    view = PdfTab()
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_view", True)
    window.add(view)
    path = os.path.join(TMP, "locked doc.pdf")
    with open(path, "wb") as f:
        f.write(b"%PDF-1.4 the fake backend reads nothing here\n%%EOF\n")
    v = V.Viewer(view, path, FakeBackend())
    V.VIEWERS[view.id()] = v
    window.focus_view(view)
    discovery = V._backend, V._backend_error
    try:
        # (a) the focused tab's Viewer still loading (no layout; its load
        # thread not run): no panel, the load's own line -- not act's
        # "nothing loaded" (review round 2). Revert: _find_all straight to
        # act.
        view.settings().set("pdf_pane_path", path)
        real_thread = V.threading.Thread
        V.threading.Thread = _NoThread
        try:
            v.start()
        finally:
            V.threading.Thread = real_thread
        F.note_active(view)
        BAR.clear()
        P.PdfPaneFindAllCommand(view).run(None)
        sublime.drain()
        said = BAR.messages[-1] if BAR.messages else None
        check("L7 (a) the focused tab loading: no panel, 'loading x.pdf...'",
              v.layout is None and F.target_of(window) is not None
              and F.target_of(window).id() == view.id()
              and window.panels == {}
              and said == "PdfPane: loading locked doc.pdf...", repr(said))
        V.VIEWERS.pop(view.id())
        view.erase_status("pdfpane")
        V.say_locked(view, path)
        locked = ("PdfPane: locked doc.pdf needs a password -- PdfPane: "
                  "Reload asks for it")
        BAR.clear()
        P.PdfPaneFindAllCommand(view).run(None)
        said = BAR.messages[-1] if BAR.messages else None
        check("L7 (b) no Viewer, locked: the tab's own line, never "
              "'still loading' or 'open one first'", said == locked,
              repr(said))
        clone = window.add(view.clone())
        window.focus_view(clone)
        BAR.clear()
        P.PdfPaneFindAllCommand(clone).run(None)
        said = BAR.messages[-1] if BAR.messages else None
        check("L7 (c) the same in a clone: the tab's line, never 'open one "
              "first'", said == locked, repr(said))
        window.focus_view(view)
        V._locked.discard(view.id())
        view.erase_status("pdfpane_err")
        view.erase_status("pdfpane")
        V._backend, V._backend_error = R.detect_backend("mupdf"), None
        BAR.clear()
        P.PdfPaneFindAllCommand(view).run(None)
        said = BAR.messages[-1] if BAR.messages else None
        check("L7 (d) no Viewer, no line, discovery answered: 'not open'",
              said == "PdfPane: locked doc.pdf is not open in this tab -- "
              "PdfPane: Reload tries again", repr(said))
        V._backend = None
        BAR.clear()
        P.PdfPaneFindAllCommand(view).run(None)
        said = BAR.messages[-1] if BAR.messages else None
        check("L7 (d) ... discovery pending: the 'loading' line",
              said == "PdfPane: locked doc.pdf is still loading -- try "
              "again", repr(said))
        # (e) review F1: a load in progress AFTER a failure line -- the
        # password's answer, a Reload of a kept tab, Q-ACT once the file is
        # back: the real attach(), its load thread not run (a Viewer, no
        # layout, "loading x.pdf..."), the old pdfpane_err still on the
        # tab. Find All, on the tab and a clone, says the load's line.
        # Revert: the err line first. Since batch 2 item 2 (rule 2-a) the
        # load's start erases that line: checked, then said again by hand
        # (a line on the tab during the load), so the key's order is still
        # pinned.
        for label, failure in loading_failures():
            tab, clone_view, loading, old = loading_after(window, failure,
                                                          label)
            check("L7 (e) %s: the load's start erased the old line (2-a)"
                  % label, bool(old) and tab.get_status("pdfpane_err") == "",
                  repr(tab.get_status("pdfpane_err")))
            tab.set_status("pdfpane_err", old)
            try:
                for where, pressed in (("the tab", tab),
                                       ("a clone", clone_view)):
                    BAR.clear()
                    P.PdfPaneFindAllCommand(pressed).run(None)
                    said = BAR.messages[-1] if BAR.messages else None
                    check("L7 (e) %s, then loading, %s: Find All says the "
                          "load's line, not the old one" % (label, where),
                          loading is not None and loading.layout is None
                          and tab.get_status("pdfpane_err") == old
                          and said == "PdfPane: loading %s doc.pdf..."
                          % label, repr(said))
            finally:
                V._locked.discard(tab.id())
                V.VIEWERS.pop(tab.id(), None)
                if loading is not None:
                    done_closing(loading)
    finally:
        V._backend, V._backend_error = discovery
        V._locked.discard(view.id())
        done_closing(v)


@row("L11")
def _():
    """Regex, case, whole word: the header names the flags on."""
    flags = pdftext.Flags(regex=True, case=True, whole_word=True)
    s = Scene(flags=flags, query="needle")
    try:
        header = rows_text(s.panel())[0]
        check("L11 the header names the flags",
              header == 'Find All  "needle"  in fake doc.pdf  [regex, case, '
              "whole word]", repr(header))
    finally:
        s.close()


@row("L13")
def _():
    """Another tab in front of the PDF: a caret move does not scroll it,
    the line says so as the window's status message (v3.12: no longer on
    the PDF tab's find key, P17); Enter brings it forward and follows.
    Revert: the in-sight test removed."""
    s = Scene()
    try:
        other = PdfTab()
        s.window.add(other)                 # covers the PDF in group 0
        s.focus(s.panel())
        y = s.view.viewport_position()
        at_row(s, 2)
        line = s.window.bar
        check("L13 a covered PDF is not scrolled; the line says why",
              s.view.viewport_position() == y and s.v._previewed is None
              and line == "PdfPane: fake doc.pdf is not in front -- Enter "
              "brings it", repr(line))
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        target = s.lst().rows[2]
        check("L13 Enter brings it forward and follows",
              s.window.focused is s.view
              and s.view.id() in s.window.selected[0]
              and s.v.search.cursor == (target.page, target.ordinal),
              "cursor=%s" % (s.v.search.cursor,))
    finally:
        s.close()


@row("L14")
def _():
    """From a clone: preview and follow move that view only; the clone
    closed, the list goes to the tab; the last view in the window closed,
    the panel is destroyed. Revert: tab_place used."""
    s = Scene(press=False)
    try:
        clone = clone_of(s.window, s.view, group=1)
        s.focus(clone)
        s.find_all()
        tab_y = s.view.viewport_position()
        s.focus(s.panel())
        clone_y = clone.viewport_position()
        at_row(s, 3)
        check("L14 a preview from the clone moves the clone only",
              clone.viewport_position() != clone_y
              and s.view.viewport_position() == tab_y,
              "clone %s tab %s" % (clone.viewport_position(),
                                   s.view.viewport_position()))
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        check("L14 follow: the clone has the keyboard, the tab unmoved",
              s.window.focused is clone
              and s.view.viewport_position() == tab_y,
              type(s.window.focused).__name__)
        s.window.remove(clone)
        V.CLOSED.add(clone.id())
        M.view_closed(clone)
        check("L14 the clone closed: the list is the tab's",
              s.lst() is not None and s.lst().pdf_view_id == s.view.id(),
              "")
        s.window.remove(s.view)
        V.CLOSED.add(s.view.id())
        M.view_closed(s.view)
        check("L14 the last view in the window closed: the panel destroyed",
              s.window.destroyed == [M.NAME] and s.lst() is None,
              repr(s.window.destroyed))
    finally:
        s.close()


@row("L15")
def _():
    """A tab on the prompt (U1): the menu, the palette and
    Prompt.find_all() open the list; the input panel's late on_cancel,
    20 ms after the show, leaves the search and the list running. Revert:
    the cancelled() path (clear_search, the list stopped)."""
    for route in ("prompt", "menu", "palette"):
        s = Scene(press=False, needles={p: 1 for p in range(30)},
                  n_pages=30)
        try:
            F._FALLBACK[s.view.id()] = "the probe's"
            F.note_active(s.view)
            bar = F.bar_for(s.window, create=True)
            bar.open(s.view, s.v, "needle")
            widget = s.window.input
            if route == "prompt":
                bar.find_all()
            elif route == "menu":
                F._BARS[s.window.id()] = bar
                P.PdfPaneMenuFindCommand(widget).run(None, do="all")
            else:
                P.PdfPaneFindAllCommand(s.view).run(None)
            sublime.drain()
            opened = s.panel() is not None and s.window.panel == M.PANEL
            cancel = widget.callbacks[2]
            cancel()                        # Sublime's late on_cancel
            settle(s.v, s.finished, 20)
            check("L15 %s: the list opens on the prompt's search" % route,
                  opened and s.v.search is not None
                  and s.v.search.query == "needle" and s.finished()
                  and len(s.lst().rows) == 30,
                  "opened=%s search=%s rows=%d" % (
                      opened, s.v.search and s.v.search.query,
                      len(s.lst().rows) if s.lst() else -1))
        finally:
            F._FALLBACK.pop(s.view.id(), None)
            s.close()


@row("L16")
def _():
    """A plugin reload carries the panel's List (C34): rows kept, the old
    generation's phantoms erased by id and drawn again, a reading list
    stopped with its line; Find All continues from the frontier. A panel
    with no carried list is destroyed. Revert: the carry removed."""
    s = Scene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 5 < len(s.lst().rows)
               < 40, 20)
        lst = s.lst()
        panel = s.panel()
        text = panel.text
        old = [i for i, _p, _c, _n in panel.phantoms()]
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()

        s.v.list_close(lst.token)       # the generation's Viewer goes
        M.carry_in(json.loads(json.dumps(data)))
        new = M._LISTS.get(s.window.id())
        check("L16 the panel's List carried: rows and text kept",
              new is not None and new is not lst and len(new.rows) ==
              len(lst.rows) and panel.text == text
              and s.window.destroyed == [], "rows=%s"
              % (len(new.rows) if new else None))
        left = [i for i in old if i in panel.phantom_info]
        check("L16 the old phantoms erased by id, drawn again",
              left == [] and new.head_id in panel.phantom_info
              and new.foot_id in panel.phantom_info, repr(left))
        check("L16 a reading list says it stopped, and how to finish it",
              "PdfPane was reloaded" in new._foot_text()
              and "Find All again to finish it" in new._foot_text(),
              new._foot_text())
        M.tick()
        check("L16 adopted by its Viewer at the next poll, not reading",
              s.v.list_subscription(new.token) is new.sub
              and new.sub is not None and not new.sub.reading, "")
        frontier = new.sub.frontier
        before = len(s.backend.xml_pages())
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 30)
        again = s.backend.xml_pages()[before:]
        check("L16 Find All continues it from the frontier",
              s.lst() is new and len(new.rows) == 60
              and min(again) >= frontier, "frontier %d, read from %s"
              % (frontier, min(again) if again else None))
        # And a panel no list was carried for.
        M.shutdown()
        M.carry_in({})
        check("L16 a panel with no carried list is destroyed",
              s.window.destroyed == [M.NAME], repr(s.window.destroyed))
    finally:
        s.close()


@row("L19")
def _():
    """An empty field, a bad regex: no panel, today's lines (U14)."""
    s = Scene(press=False)
    try:
        field(s.window, "")
        BAR.clear()
        F.act(s.window, "all")
        sublime.drain()
        check("L19 an empty field: no panel, the line",
              s.panel() is None and BAR.messages[-1:] ==
              ["PdfPane: search first, then Find All lists them"],
              repr(BAR.messages[-1:]))
        field(s.window, "needle")
        s.v.start_search("needle")
        F._state(s.window).options = pdftext.Flags(regex=True)
        field(s.window, "nee(dle")
        BAR.clear()
        F.act(s.window, "all")
        sublime.drain()
        check("L19 a bad regex: no panel, its line, the old search left",
              s.panel() is None and BAR.messages
              and "not a regular expression" in BAR.messages[-1]
              and s.v.search.query == "needle", repr(BAR.messages[-1:]))
    finally:
        field(s.window, "needle")
        s.close()


@row("L25")
def _():
    """After every write the panel is read-only again and its undo stack
    empty. Revert: set_read_only(True) dropped."""
    s = Scene(needles={p: 1 for p in range(30)}, n_pages=30)
    try:
        panel = s.panel()
        check("L25 read-only after every write, the stack cleared each time",
              panel.read_only and panel.writes > 3
              and panel.undo_clears == panel.writes and panel.edits == [],
              "writes=%d clears=%d" % (panel.writes, panel.undo_clears))
        before = panel.text
        refused = panel.refused_edits
        panel.insert(None, 0, "typed")
        check("L25 a keystroke reaches no row", panel.text == before
              and panel.refused_edits == refused + 1, "")
    finally:
        s.close()


@row("L26")
def _():
    """A caret on the last row's end stays there through an append (rows
    end in "\\n"); links and outlines stay on their rows. Revert: rows
    written as "\\n" + row."""
    s = Scene(press=False, needles={p: 1 for p in range(20)}, n_pages=20,
              sidecar=True)
    try:
        s.backend.delay = 0.03
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and len(s.lst().rows) >= 3,
               20)
        lst = s.lst()
        panel = s.panel()
        n = len(lst.rows)
        end = panel.line(lst.starts[n - 1]).end()
        panel.selection[:] = [sublime.Region(end)]
        plant(lst, n - 1, ("source", "/a/b.tex", 3, 1, False))
        outline = panel.regions[M.REGION_PREFIX + str(lst.batches)][-1]
        settle(s.v, s.finished, 20)
        check("L26 more rows came", len(lst.rows) > n, "%d -> %d"
              % (n, len(lst.rows)))
        check("L26 the caret stays on the end of its row",
              panel.selection[-1].b == end, "%d vs %d"
              % (panel.selection[-1].b, end))
        check("L26 the link and the outline stay on the row",
              underlined(panel, lst, n - 1) == ["b.tex:3"]
              and outline in [r for v in panel.regions.values() for r in v]
              and panel.text[outline[0]:outline[1]] == "needle",
              repr(underlined(panel, lst, n - 1)))
    finally:
        s.close()


@row("L27")
def _():
    """Escape in the PDF tab while the list is shown: the list closes
    (Default's hide_panel), the search stays; a second Escape clears.
    Revert: the context removed (the first Escape clears)."""
    s = Scene()
    try:
        s.focus(s.view)
        first, _a = keys(s.view, "escape", panel_visible=True)
        check("L27 the first Escape in the tab is Sublime's hide_panel",
              first == "sublime", first)
        s.window.run_command("hide_panel", {"panel": M.PANEL})
        second, _a = keys(s.view, "escape")
        check("L27 the second Escape clears", second == "pdf_pane_find_clear"
              and s.v.search is not None, second)
        for platform in ("Windows", "OSX"):
            s.window.run_command("show_panel", {"panel": M.PANEL})
            got, _a = keys(s.view, "escape", platform)
            check("L27 %s keymap: the same" % platform, got == "sublime",
                  got)
    finally:
        s.close()


@row("L28")
def _():
    """Each find key in the panel hands off: the PDF view has the
    keyboard, then that key's PdfPane command runs there; a preview before
    the key is on Back. In a results tab the keys stay Sublime's (T7's
    half). Reverts: the bindings removed (the key is Sublime's, R2's dead
    panel); bound on setting.pdf_pane_matches (a tab hands off)."""
    table = {"Linux": [("ctrl+f", "pdf_pane_find"),
                       ("ctrl+i", "pdf_pane_find"),
                       ("ctrl+shift+i", "pdf_pane_find"),
                       ("ctrl+h", "pdf_pane_no_replace"),
                       ("f3", "pdf_pane_find_next"),
                       ("shift+f3", "pdf_pane_find_next"),
                       ("alt+f3", "pdf_pane_find_first")],
             "OSX": [("super+f", "pdf_pane_find"),
                     ("super+i", "pdf_pane_find"),
                     ("super+shift+i", "pdf_pane_find"),
                     ("super+alt+f", "pdf_pane_no_replace"),
                     ("f3", "pdf_pane_find_next"),
                     ("shift+f3", "pdf_pane_find_next"),
                     ("ctrl+super+g", "pdf_pane_find_first")]}
    table["Windows"] = table["Linux"]
    for platform, entries in table.items():
        for key, command in entries:
            s = Scene()
            try:
                panel = s.panel()
                s.focus(panel)
                at_row(s, 1)
                back = len(s.v.tab_place.back)
                bound, args = keys(panel, key, platform)
                ok = bound == "pdf_pane_matches_handoff" \
                    and args["command"] == command
                if ok:
                    P.PdfPaneMatchesHandoffCommand(panel).run(None, **args)
                    focused = s.window.focused is s.view
                    sublime.drain()
                    ran = (command in [c for c, _a in s.window.commands]
                           if args.get("window")
                           else command in [c for c, _a in
                                            getattr(s.view, "commands", [])])
                    ok = focused and ran and \
                        len(s.v.tab_place.back) == back + 1 \
                        and F.target_of(s.window).id() == s.view.id()
                tab = PdfTab()
                tab.settings().set("pdf_pane_matches", True)
                tab.settings().set("pdf_pane_matches_tab", True)
                in_tab, _a = keys(tab, key, platform)
                check("L28 %s %s: hands off to the PDF, runs %s; a tab's is "
                      "Sublime's" % (platform, key, command),
                      ok and in_tab == "sublime",
                      "bound=%s tab=%s" % (bound, in_tab))
            finally:
                s.close()
    s = Scene()
    try:
        panel = s.panel()
        enter, _a = keys(panel, "enter")
        tab = PdfTab()
        tab.settings().set("pdf_pane_matches", True)
        tab.settings().set("pdf_pane_matches_tab", True)
        check("L28/T6 Enter follows in both forms; the panel's Escape does "
              "not match in a tab", enter == "pdf_pane_matches_follow"
              and keys(tab, "enter")[0] == "pdf_pane_matches_follow"
              and keys(tab, "escape")[0] != "pdf_pane_matches_escape", "")
    finally:
        s.close()


@row("L29")
def _():
    """The follow, not-live and stale lines go on the PDF tab's
    pdfpane_find key; the not-in-front line is the window's status message
    and no key (v3.12, finding 1); nothing is set on the panel view (T19,
    the panel's half). Revert: set on the panel view."""
    s = Scene()
    try:
        panel = s.panel()
        s.focus(panel)
        at_row(s, 1)
        P.PdfPaneMatchesFollowCommand(panel).run(None)
        follow = s.view._st.get("pdfpane_find")
        s.v.start_search("hay")             # the list is not live now
        s.focus(panel)
        at_row(s, 2)
        P.PdfPaneMatchesFollowCommand(panel).run(None)
        not_live = s.view._st.get("pdfpane_find")
        other = PdfTab()
        s.window.add(other)
        s.focus(panel)
        key = s.view._st.get("pdfpane_find")
        at_row(s, 3)
        front = s.window.bar
        check("L29 the follow line on the PDF tab's find key",
              follow is not None and "match" in follow, repr(follow))
        check("L29 a list that is not live says whose its rows are",
              not_live == 'PdfPane: "needle" (the list) -- page %d; the find '
              'panel now searches "hay"' % (s.lst().rows[2].page + 1),
              repr(not_live))
        check("L29 not in front: the window's message, the key unmoved",
              front == "PdfPane: fake doc.pdf is not in front -- Enter "
              "brings it" and s.view._st.get("pdfpane_find") == key,
              repr(front))
        check("L29 nothing set on the panel view", panel.panel_status == {},
              repr(panel.panel_status))
    finally:
        s.close()


@row("L30")
def _():
    """A new list erases the previous list's phantoms by id and its
    pdfpane_m_* and link keys before writing (R2: a create would collapse
    them to 0). Revert: the erasing left to create_output_panel."""
    s = Scene(sidecar=True)
    try:
        panel = s.panel()
        lst = s.lst()
        plant(lst, 0, ("source", "/a/b.tex", 3, 1, False))
        old_ids = [i for i, _p, _c, _n in panel.phantoms()]
        old_keys = [k for k in panel.regions
                    if k.startswith((M.REGION_PREFIX, M.LINKS_PREFIX))]
        s.focus(s.view)
        field(s.window, "hay")
        F.act(s.window, "all")
        settle(s.v, s.finished, 20)
        gone = [r.a for r in panel.query_phantoms(old_ids)]
        check("L30 the old list's phantoms erased by id",
              s.lst() is not lst and all(a == -1 for a in gone),
              repr(gone))
        check("L30 its outline keys erased, the new list's alone",
              all(k not in panel.regions or panel.regions[k] !=
                  [] and s.lst().batches >= int(k[len(M.REGION_PREFIX):])
                  for k in old_keys)
              and all(panel.text[a:b] == "hay" for k, v in
                      panel.regions.items() if k.startswith(M.REGION_PREFIX)
                      for a, b in v),
              repr(sorted(panel.regions)))
    finally:
        field(s.window, "needle")
        s.close()


# -- links

class Lookups:
    """source_of_hit, answered on demand: every ask recorded."""

    def __init__(self, v, answer=None):
        self.v = v
        self.asked = []
        self.pending = []
        self.answer = answer
        v.sync_usable = lambda: True
        v.has_sidecar = lambda: True
        V.synctex_tool = lambda: "synctex"

    def install(self):
        real = self.v.source_of_hit

        def ask(token, row, done):
            self.asked.append((row.page, row.ordinal))
            if not self.v.reads_open:
                return "waiting"
            self.pending.append(done)
            return None
        self.v.source_of_hit = ask
        self.real = real
        return self

    def answer_all(self, answer):
        while self.pending:
            self.pending.pop(0)(answer)


REAL_TOOL = V.synctex_tool


@row("S1")
def _():
    """No sidecar: no column, no note. A sidecar and no tool (the load's
    probe found none): the column reserved all the same, and the source
    links line says what helps (v3.15, L7, L2). Revert: the column drawn
    without a sidecar."""
    s = Scene()
    try:
        M.tick()
        check("S1 no sidecar: no link column, no note",
              s.lst().link_keys == {} and not s.lst().reserved
              and M.RESERVED not in s.panel().text
              and "synctex" not in s.lst()._head_text(), "")
        s.v.has_sidecar = lambda: True
        s.v.sync_absent = True              # the load's probe found none
        s.focus(s.view)
        field(s.window, "hay")
        F.act(s.window, "all")
        settle(s.v, s.finished, 20)
        M.tick()
        head = s.lst()._head_text()
        check("S1 a sidecar and no tool: the run reserved, the line says "
              "what helps, nothing looked up", s.lst().reserved
              and M.RESERVED in s.panel().text and s.lst().link_keys == {}
              and "source links: " + M.PAUSED["tool"] in head
              and "Find All again" not in head, head)
        field(s.window, "needle")
    finally:
        s.close()


@row("S2")
def _():
    """The panel looks up only the rows on screen, one at a time, newest
    viewport first; rows scrolled away before their turn are dropped.
    Revert: the whole list looked up."""
    s = Scene(needles={p: 1 for p in range(40)}, n_pages=40, sidecar=True)
    try:
        look = s.look
        panel = s.panel()
        M.tick()
        visible = s.lst().visible_rows()
        check("S2 one lookup at a time, the first row on screen",
              look.asked == [(s.lst().rows[visible[0]].page, 0)]
              and len(visible) < 10, "asked=%s visible=%s"
              % (look.asked, visible))
        waiting = set(s.lst().waiting)
        panel.top = 30                      # scrolled away
        look.answer_all(("source", "/a/x.tex", 1, 1, False))
        M.tick()
        on_screen = set(s.lst().visible_rows())
        check("S2 rows scrolled away before their turn are dropped",
              not (s.lst().waiting - on_screen - {s.lst().asked})
              and (waiting - {visible[0]}) & set(s.lst().link_keys) == set(),
              "waiting=%s" % sorted(s.lst().waiting))
        for _ in range(20):
            look.answer_all(("source", "/a/x.tex", 1, 1, False))
            M.tick()
        asked_pages = {page for page, _o in look.asked}
        check("S2 never the whole list", len(look.asked) < 15
              and all(s.lst().rows[i].page in asked_pages
                      for i in s.lst().visible_rows()),
              "%d asked of %d" % (len(look.asked), len(s.lst().rows)))
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


# The .tex files a link may open (T21: a press checks the file is there
# first). Real files where this machine can hold them -- a folder with a
# space, a name with & and " -- and, for the paths it cannot (a Windows
# drive path, the rows' short /a/b.tex), the one stub: M._isfile answers
# them present, and nothing else.
os.makedirs(os.path.join(TMP, "Git Repos"))
HOSTILE = [os.path.join(TMP, "Git Repos", "ch 1.tex"),
           "C:\\Users\\x\\Git Repos\\ch 1.tex",
           os.path.join(TMP, 'a & "b".tex')]
for _path in (HOSTILE[0], HOSTILE[2]):
    open(_path, "w").close()
ON_DISK = {HOSTILE[1], "/a/b.tex"}
_REAL_ISFILE = M._isfile
M._isfile = lambda path: path in ON_DISK or _REAL_ISFILE(path)


@row("S3")
def _():
    """A double-click on a link opens path:line:col with ENCODED_POSITION,
    for a folder with a space, a Windows path with its drive colon, a name
    with & and "; the link's text is the base name and line as they are.
    Revert: the opened path built from the label."""
    s = Scene(sidecar=True)
    try:
        lst = s.lst()
        panel = s.panel()
        for index, path in enumerate(HOSTILE):
            plant(lst, index, ("source", path, 12, 1, False))
            base = ntpath.basename(path) if "\\" in path \
                else os.path.basename(path)
            check("S3 %s: the link's text is the name and line" % base,
                  run_of(panel, lst, index).rstrip() == base + ":12"
                  and underlined(panel, lst, index) == [base + ":12"],
                  repr(run_of(panel, lst, index)))
            del s.window.opened[:]
            double_click(panel, link_point(panel, lst, index))
            check("S3 %s: the press opens path:12:1, encoded" % base,
                  s.window.opened == [("%s:12:1" % path,
                                       sublime.ENCODED_POSITION)],
                  repr(s.window.opened))
    finally:
        s.close()


@row("S5")
def _():
    """Declined: no new lookups; a found link opens directly, its text and
    a waiting row's blank run as in every state (C73), the header and the
    foot say `source links: from the build of ...; new ones after a
    Reload` (v3.13); rows preview and follow with no dialog, nothing read
    (T18, C27). Revert: a lookup in the declined state."""
    s = Scene(needles={p: 1 for p in range(20)}, n_pages=20, sidecar=True)
    try:
        look = s.look
        lst = s.lst()
        panel = s.panel()
        plant(lst, 0, ("source", "/a/b.tex", 7, 1, False))
        del look.asked[:]
        s.v._enter(declined.CHANGED, s.v.disk[1])
        M.tick()
        check("S5 declined: no lookup", look.asked == [], repr(look.asked))
        ends = head_foot(panel)
        check("S5 a found link reads b.tex:7, the header and foot the build",
              run_of(panel, lst, 0) == "b.tex:7".ljust(M.LINK_WIDTH)
              and all("source links: from the build of 14 Nov " in end
                      and "; new ones after a Reload -- " in end
                      for end in ends), "%r %r" % (run_of(panel, lst, 0),
                                                   ends))
        check("S5 a waiting row is its blank run (C73)",
              all(run_of(panel, lst, i) == " " * M.LINK_WIDTH
                  for i in range(1, 5)), repr(run_of(panel, lst, 1)))
        reads = len(s.backend.reads)
        renders = s.backend.renders
        asked = []
        P.sublime.ok_cancel_dialog = lambda *a, **k: asked.append(a) or True
        s.focus(s.panel())
        at_row(s, 3)
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        double_click(panel, link_point(panel, lst, 0))
        check("T18 changed: a row previews and follows, the link opens, "
              "no dialog, nothing read", asked == []
              and len(s.backend.reads) == reads
              and s.backend.renders == renders
              and s.window.opened[-1][0] == "/a/b.tex:7:1"
              and s.window.focused is s.view, "reads %d -> %d opened %s"
              % (reads, len(s.backend.reads), s.window.opened[-1:]))
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


@row("S6")
def _():
    """A stale sidecar: the header says so once, in the answer's own words,
    and the links' underline is drawn in a dim scope, chosen when the list
    opens from the worker's last verdict (C79, rule R); a fresh one's in
    the link scope. Revert: the scope fixed."""
    said = "SyncTeX data is from another build: 13 pages, this PDF has 12"
    real = V.Viewer.shown_stale
    for stale in (True, False):
        V.Viewer.shown_stale = lambda self, stale=stale: stale
        s = Scene(sidecar=True)
        try:
            look = s.look
            M.tick()
            look.answer_all(("source", "/a/b.tex", 3, 1, stale,
                             said if stale else ""))
            M.tick()
            lst = s.lst()
            key = lst.link_keys.get(0)
            scope = s.panel().region_args.get(key, (None,))[0]
            want = M.LINK_DIM_SCOPE if stale else M.LINK_SCOPE
            check("S6 stale=%s: the header's note" % stale,
                  (("(%s -- links may be off)" % said)
                   in lst._head_text()) == stale, lst._head_text())
            check("S6 stale=%s: the underline's scope is %s" % (stale, want),
                  scope == want and s.panel().region_args[key][2]
                  == M.LINK_FLAGS, repr(s.panel().region_args.get(key)))
        finally:
            V.Viewer.shown_stale = real
            s.close()


@row("T8b")
def _():
    """His Q2, the panel: the PDF changed while shown -> re-listed, the
    caret kept by (page, ordinal); while hidden -> stale: its link regions
    kept and no region call made (S7 and P14, his decision 2026-11-17), a
    double-click on a link opens its stored source, a caret move previews
    nothing, re-listed when the poll sees it shown, nothing read until
    then. Reverts: the poll check removed; the erase at stale put back;
    the hook declining a stale row's link."""
    s = Scene(needles={p: 1 for p in range(20)}, n_pages=20, sidecar=True)
    try:
        look = s.look
        M.tick()
        look.answer_all(("source", "/a/b.tex", 3, 1, False))
        lst = s.lst()
        s.focus(s.panel())
        at_row(s, 5)
        keep = lst.rows[5][:2]
        new_version(s.v)
        s.v._lists_reclaimed()
        settle(s.v, s.finished, 20)
        check("T8b shown: re-listed, the caret on the same page and match",
              s.lst() is lst and lst.identity.claim == s.v.claim
              and lst.rows[s.panel().caret_line() - 2][:2] == keep,
              "line %d" % s.panel().caret_line())
        # Hidden at the change.
        panel = s.panel()
        plant(lst, 0, ("source", "/a/b.tex", 3, 1, False))
        point = link_point(panel, lst, 0)
        s.focus(s.view)
        s.window.run_command("hide_panel", {"panel": M.PANEL})
        reads = len(s.backend.xml_pages())
        calls = link_calls(panel)
        erases = getattr(panel, "link_erases", 0)
        new_version(s.v)
        s.v._lists_reclaimed()
        pump(s.v, 0.2)
        M.tick()
        check("S7 stale: its link regions kept, the text kept",
              lst.stale and underlined(panel, lst, 0) == ["b.tex:3"]
              and run_of(panel, lst, 0).rstrip() == "b.tex:3",
              repr(sorted(panel.regions)))
        check("P14 a hidden panel's build: no region call, no link written",
              link_calls(panel) == calls
              and getattr(panel, "link_erases", 0) == erases,
              "%r -> %r, erases %d -> %d" % (
                  calls, link_calls(panel), erases,
                  getattr(panel, "link_erases", 0)))
        del s.window.opened[:]
        answer = double_click(panel, point)
        check("S7 a double-click on a stale row's link opens its source",
              s.window.opened == [("/a/b.tex:3:1", sublime.ENCODED_POSITION)]
              and answer == ("pdf_pane_matches_open", {"index": 0}),
              "%r %r" % (answer, s.window.opened))
        y = s.view.viewport_position()
        s.panel().press(4)
        caret_tick()
        check("S7 a caret move on a stale row previews nothing",
              s.view.viewport_position() == y, "")
        check("T8b hidden: nothing read until it is shown",
              len(s.backend.xml_pages()) == reads, "%d -> %d"
              % (reads, len(s.backend.xml_pages())))
        s.window.run_command("show_panel", {"panel": M.PANEL})
        M.tick()                        # the poll sees it shown (switcher)
        settle(s.v, s.finished, 20)
        check("T8b shown from the switcher: re-listed at the poll",
              not lst.stale and lst.identity.claim == s.v.claim
              and len(s.backend.xml_pages()) > reads, "")
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


@row("S7")
def _():
    """His decision 2026-11-17 (for the source links "same behavior" as
    the page labels: "a link is a link, whether it works or not"): a stale
    panel (hidden at the change) and an inert one (changed under another
    search) keep their found links underlined, with no region call; a
    double-click on one opens the source stored for it exactly once, no
    lookup, as a frozen tab's link does; a file gone says `... is no
    longer at <path>` and opens nothing; `no source` stays its text; a
    double-click elsewhere on the row still says why it cannot follow;
    the header and the foot say `source links: from the build of ...` in
    the claimed state too, as a frozen tab's (the coordinator's call); a
    re-list (_reset) takes the old regions away with the rows, and the new
    rows' answers are underlined afresh. Reverts: the erase at stale, the
    erase at inert, the hook or the open declining a stale or inert list's
    link, no erase at the re-list, `_dated` false for a stale or inert
    panel."""
    gone = os.path.join(TMP, "Git Repos", "ch 9.tex")
    for arm in ("stale", "inert"):
        s = Scene(needles={p: 1 for p in range(10)}, n_pages=10,
                  sidecar=True)
        try:
            look = s.look
            lst, panel = s.lst(), s.panel()
            plant(lst, 0, ("source", "/a/b.tex", 3, 1, False))
            plant(lst, 1, ("source", gone, 9, 1, False))
            plant(lst, 2, ("none", "SyncTeX could not place that line"))
            keys = dict(lst.link_keys)
            live_ends = head_foot(panel)
            built = lst.identity.built      # the build the links came from
            if arm == "stale":
                s.focus(s.view)
                s.window.run_command("hide_panel", {"panel": M.PANEL})
            else:
                s.v.start_search("hay")
                settle(s.v, lambda: s.v.search is not None
                       and s.v.search.query == "hay", 5)
            calls = link_calls(panel)
            erases = getattr(panel, "link_erases", 0)
            new_version(s.v)
            s.v._lists_reclaimed()
            pump(s.v, 0.2)
            M.tick()
            state = lst.stale if arm == "stale" else (
                lst.inert and not lst.stale)
            check("S7 %s: its found links still underlined, no region call"
                  % arm, state and lst.link_keys == keys
                  and underlined(panel, lst, 0) == ["b.tex:3"]
                  and underlined(panel, lst, 1) == ["ch 9.tex:9"]
                  and link_calls(panel) == calls
                  and getattr(panel, "link_erases", 0) == erases,
                  "stale %s inert %s keys %r calls %r -> %r erases %d -> %d"
                  % (lst.stale, lst.inert, lst.link_keys, calls,
                     link_calls(panel), erases,
                     getattr(panel, "link_erases", 0)))
            check("S7 %s: `no source` stays its text, no underline" % arm,
                  run_of(panel, lst, 2).rstrip() == M.NO_SOURCE
                  and underlined(panel, lst, 2) == [],
                  repr(run_of(panel, lst, 2)))
            line = "source links: from the build of %s -- " % M._when(
                lst.identity.built)
            ends = head_foot(panel)
            check("S7 %s: the header and the foot name the links' build"
                  % arm, s.v.reading_state() is None and len(ends) == 2
                  and built is not None and lst.identity.built == built
                  and all(end.lstrip(" —").startswith(line) for end in ends)
                  and not any(line in end for end in live_ends), repr(ends))
            asked = len(look.asked)
            reads = len(s.backend.reads)
            del s.window.opened[:]
            answer = double_click(panel, link_point(panel, lst, 0))
            check("S7 %s: a double-click on a link opens its source once, "
                  "nothing looked up or read" % arm,
                  answer == ("pdf_pane_matches_open", {"index": 0})
                  and s.window.opened == [("/a/b.tex:3:1",
                                           sublime.ENCODED_POSITION)]
                  and len(look.asked) == asked
                  and len(s.backend.reads) == reads,
                  "%r %r asked %d -> %d" % (answer, s.window.opened, asked,
                                            len(look.asked)))
            del s.window.opened[:]
            answer = double_click(panel, link_point(panel, lst, 1))
            check("S7 %s: a .tex that is gone: nothing opened, the line says "
                  "where" % arm, answer == ("pdf_pane_matches_open",
                                            {"index": 1})
                  and s.window.opened == []
                  and s.view._st.get("pdfpane_find") ==
                  "PdfPane: ch 9.tex is no longer at %s" % gone,
                  "%r %r %r" % (answer, s.window.opened,
                                s.view._st.get("pdfpane_find")))
            snippet = lst._column(0) + M.LINK_WIDTH + 4
            at_row(s, 0)                # the first press: the caret there
            answer = double_click(panel, snippet)
            check("S7 %s: a double-click off the link still says why it "
                  "cannot follow" % arm,
                  answer == ("pdf_pane_matches_follow", {})
                  and s.window.opened == []
                  and s.view._st.get("pdfpane_find") == lst._usable(),
                  "%r %r" % (answer, s.view._st.get("pdfpane_find")))
            # The re-list: Find All again on the list's word (inert), the
            # panel shown from the switcher (stale).
            erases = getattr(panel, "link_erases", 0)
            if arm == "stale":
                s.window.run_command("show_panel", {"panel": M.PANEL})
                M.tick()
            else:
                s.v.start_search("needle")
                s.focus(s.view)
                F.act(s.window, "all")
            settle(s.v, s.finished, 20)
            check("S7 %s re-listed: the old link regions gone with the rows"
                  % arm, s.lst() is lst and not lst.stale and not lst.inert
                  and lst.link_keys == {}
                  and not [k for k in panel.regions
                           if k.startswith(M.LINKS_PREFIX)]
                  and getattr(panel, "link_erases", 0) == erases + 1
                  and run_of(panel, lst, 0) == " " * M.LINK_WIDTH,
                  "keys %r regions %r erases %d -> %d" % (
                      lst.link_keys, sorted(
                          k for k in panel.regions
                          if k.startswith(M.LINKS_PREFIX)), erases,
                      getattr(panel, "link_erases", 0)))
            M.tick()
            look.answer_all(("source", "/a/b.tex", 5, 1, False))
            del s.window.opened[:]
            answer = double_click(panel, link_point(panel, lst, 0))
            check("S7 %s re-listed: the new answers underlined and open"
                  % arm, underlined(panel, lst, 0) == ["b.tex:5"]
                  and s.window.opened == [("/a/b.tex:5:1",
                                           sublime.ENCODED_POSITION)],
                  "%r %r" % (underlined(panel, lst, 0), s.window.opened))
        finally:
            V.synctex_tool = REAL_TOOL
            s.close()


@row("S8")
def _():
    """(v3.12) The link's text and `no source` are plain text, HTML-free: a
    `.tex` named `a & "b".tex` is written as it is; a double-click opens
    the stored absolute path. Revert: the label escaped as markup."""
    s = Scene(sidecar=True)
    try:
        lst = s.lst()
        panel = s.panel()
        plant(lst, 0, ("source", HOSTILE[2], 3, 1, False))
        plant(lst, 1, ("none", "SyncTeX could not place that line"))
        check("S8 the texts are as they are, no markup",
              run_of(panel, lst, 0).rstrip() == 'a & "b".tex:3'
              and run_of(panel, lst, 1).rstrip() == M.NO_SOURCE
              and "&amp;" not in panel.text and "<" not in panel.text,
              repr((run_of(panel, lst, 0), run_of(panel, lst, 1))))
        del s.window.opened[:]
        double_click(panel, link_point(panel, lst, 0))
        check("S8 a double-click opens the stored absolute path",
              s.window.opened == [(HOSTILE[2] + ":3:1",
                                   sublime.ENCODED_POSITION)],
              repr(s.window.opened))
    finally:
        s.close()


@row("S10")
def _():
    """Every phantom's colours are var(--...): the status phantoms, the
    header (v3.13: links are text, coloured by their scopes). Revert: a
    literal colour. (A scheme switch redrawing them is RT14's.)"""
    s = Scene()
    try:
        lst = s.lst()
        lst.notes["stale"] = "  (stale)"
        lst._say()
        contents = [c for _i, _p, c, _n in s.panel().phantoms()]
        literal = [c for c in contents
                   if re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|color: *[a-z]+;",
                                c)]
        check("S10 every phantom's colour is a var(--...)",
              len(contents) >= 2 and not literal
              and all("var(--" in c for c in contents if "color" in c),
              repr(literal[:1]))
    finally:
        s.close()


@row("T18")
def _():
    """In every reads state a found link opens, a live row's follow goes,
    with no dialog and nothing read; the header and the foot say `source
    links: from the build of ...` outside claimed and not inside, both ways
    across a put-back, and the link's text never changes nor is redrawn
    (C73, P14). Revert: the state check kept for links."""
    for state in ("changed", "writing", "reloading", "gone", "paused"):
        s = Scene(sidecar=True)
        try:
            lst = s.lst()
            panel = s.panel()
            plant(lst, 0, ("source", "/a/b.tex", 7, 1, False))
            plain = run_of(panel, lst, 0)
            ends_before = head_foot(s.panel())
            drawn = link_calls(panel)
            if state == "paused":
                s.v._pause()
            else:
                s.v._enter(state, s.v.disk[1])
            M.tick()
            out = run_of(panel, lst, 0)
            ends_during = head_foot(s.panel())
            reads = len(s.backend.reads)
            double_click(panel, link_point(panel, lst, 0))
            s.focus(s.panel())
            at_row(s, 1)
            P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
            s.v._enter(declined.CLAIMED, s.v.disk[1])
            M.tick()
            back = run_of(panel, lst, 0)
            ends_after = head_foot(s.panel())
            line = "source links: from the build of 14 Nov "
            check("T18 %s: the link opens, the row follows, nothing read; "
                  "the build in the header and foot, and back" % state,
                  s.window.opened and s.window.opened[-1][0] ==
                  "/a/b.tex:7:1" and len(s.backend.reads) == reads
                  and plain == out == back
                  and out == "b.tex:7".ljust(M.LINK_WIDTH)
                  and not any(line in end for end in ends_before + ends_after)
                  and all(line in end for end in ends_during)
                  and s.window.focused is s.view,
                  "%r | %r | %r" % (ends_before, ends_during, ends_after))
            check("P14 %s: no link text written, no region added at the "
                  "state's edges" % state, link_calls(panel) == drawn,
                  "%r -> %r" % (drawn, link_calls(panel)))
        finally:
            s.close()


@row("R3-1")
def _():
    """Review 3, 1: a lookup in flight when doc_gen moves with the claim
    unchanged (a Reload or Revert of the same file) has its answer dropped
    by the Viewer; the list asks again, and the rows get their links.
    Revert: no re-ask (every row the dim "..." for good)."""
    s = Scene(needles={p: 1 for p in range(20)}, n_pages=20)
    gate = threading.Event()
    real_probe = V.synctex.probe_point_at
    try:
        s.v.sync_usable = lambda: True
        s.v.has_sidecar = lambda: True
        V.synctex_tool = lambda: "synctex"
        calls = []

        class Hit:
            line, column, path = 3, 1, "/a/b.tex"

        def lookup(page, sx, sy):
            calls.append(page)
            gate.wait(10)
            return ("found", Hit(), "/a/b.tex", None, False, 0)
        s.v._lookup_source = lookup
        V.synctex.probe_point_at = lambda *a: (0.0, 0.0)
        lst = s.lst()
        M.tick()
        settle(s.v, lambda: calls, 3)
        s.v.doc_gen += 1            # reload() -> _drop_text(), same claim
        gate.set()
        pump(s.v, 0.2)
        dropped = len(calls)
        for _ in range(6):
            M.tick()
            pump(s.v, 0.1)
        found = [i for i, a in lst.sources.items() if a[0] == "source"]
        check("R3-1 a dropped lookup is asked again; the rows get links",
              len(calls) > dropped and found,
              "calls %d -> %d, found %s" % (dropped, len(calls), found))
    finally:
        gate.set()
        V.synctex.probe_point_at = real_probe
        V.synctex_tool = REAL_TOOL
        s.close()


@row("R3-2")
def _():
    """Review 3, 2 (U5): a finished list, the search cleared and the same
    word searched again, Find All: the list is live on the new session
    without reading anything; a follow says the match, and F3 goes on
    from the followed one. Revert: no rebind (not live; F3 from the
    session's own cursor)."""
    s = Scene()
    try:
        lst = s.lst()
        s.v.clear_search()
        s.v.start_search("needle")
        settle(s.v, lambda: s.v.search is not None, 5)
        s.focus(s.view)
        F.act(s.window, "all")
        pump(s.v, 0.3)
        sub = s.v.list_subscription(lst.token)
        check("R3-2 Find All on the finished list: the same list, live, "
              "nothing read for it", s.lst() is lst
              and s.v.list_live(lst.token) and sub.final == listing.DONE
              and not s.v._listing and not s.v._xml_list,
              "live=%s final=%s listing=%s" % (s.v.list_live(lst.token),
                                               sub.final, s.v._listing))
        s.focus(s.panel())
        at_row(s, 1)
        at_row(s, 2)
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        line = s.view._st.get("pdfpane_find") or ""
        settle(s.v, lambda: False, 0.3)
        s.v.step_search(1, s.v.tab_place)
        settle(s.v, lambda: s.v._pending_step is None, 5)
        nxt = lst.rows[3]
        check("R3-2 the follow names the match; F3 goes on from it",
              "now searches" not in line and "match" in line
              and s.v.search.cursor == (nxt.page, nxt.ordinal),
              "%r cursor=%s want %s" % (line, s.v.search.cursor,
                                        (nxt.page, nxt.ordinal)))
    finally:
        s.close()


@row("R3-2b")
def _():
    """Review 3, 2: a follow on a live list whose row's page the session
    has not read yet (a finished list made live on a new session): the
    row's band and the cursor on it, a line naming the match, and the page
    read at once, so F3 knows its later matches. Revert: the old fall to
    the not-live line."""
    s = Scene(needles={1: 1, 3: 1, 5: 3, 8: 1})
    try:
        lst = s.lst()
        row = [r for r in lst.rows if r.page == 5][0]
        s.v.search.resolved.pop(5, None)      # not read by this session
        s.focus(s.panel())
        at_row(s, lst.rows.index(row))
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        line = s.view._st.get("pdfpane_find") or ""
        read = settle(s.v, lambda: 5 in s.v.search.resolved, 5)
        check("R3-2b an unread page: the cursor on the row, the line names "
              "it, the page read", s.v.search.cursor == (5, 0)
              and line == "PdfPane: 'needle' -- page 6, match 1 on that page"
              and read, "%r cursor=%s read=%s" % (line, s.v.search.cursor,
                                                 read))
        s.v.step_search(1, s.v.tab_place)
        settle(s.v, lambda: s.v._pending_step is None, 5)
        check("R3-2b then F3 goes to the page's next match",
              s.v.search.cursor == (5, 1), repr(s.v.search.cursor))
    finally:
        s.close()


@row("R3-3")
def _():
    """Review 3, 3: the PDF covered by another tab that is the window's
    active view, the keyboard in the panel: the not-in-front line is on
    the status phantom (the bar shows the covering tab's keys), and goes
    when Enter brings the PDF forward. Revert: the line on the tab's key
    only."""
    s = Scene()
    try:
        other = PdfTab()
        s.window.add(other)
        s.focus(other)
        s.focus(s.panel())
        at_row(s, 2)
        foot = s.panel().phantom_info[s.lst().foot_id][1]
        check("R3-3 not in front: the line on the status phantom",
              "fake doc.pdf is not in front -- Enter brings it" in foot,
              re.sub(r"<[^>]+>", " ", foot))
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        foot = s.panel().phantom_info[s.lst().foot_id][1]
        check("R3-3 Enter brought it forward: the line goes",
              "not in front" not in foot, re.sub(r"<[^>]+>", " ", foot))
    finally:
        s.close()


@row("R3-4")
def _():
    """Review 3, 4: re-listed while shown, the caret to be kept on row 40;
    he moves to row 2 before row 40 is listed again: his move stands.
    Revert: the keep kept past his move (the caret thrown to row 40)."""
    s = Scene(needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        lst = s.lst()
        s.focus(s.panel())
        at_row(s, 40)
        s.backend.delay = 0.03
        new_version(s.v)
        s.v._lists_reclaimed()
        settle(s.v, lambda: 3 < len(lst.rows) < 30, 20)
        at_row(s, 2)
        mine = s.panel().caret_line()
        settle(s.v, s.finished, 30)
        check("R3-4 his own row change is not undone by the re-list",
              s.panel().caret_line() == mine and s.finished(),
              "line %d -> %d" % (mine, s.panel().caret_line()))
    finally:
        s.close()


@row("R3-5")
def _():
    """Review 3, 5: the PDF tab closed while its only clone is in another
    window (a hand-over): this window's panel is destroyed, and no
    subscription is left parked for the heir to read for a retired list.
    Revert: retire lets go only of the subscription in its Viewer."""
    s = Scene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows),
               20)
        lst = s.lst()
        s.v._list_heir = lambda: object()       # a clone elsewhere inherits
        s.window.remove(s.view)
        s.v.close()                             # on_pre_close's hand-over
        M.view_closed(sublime.fresh(s.view))
        dead = [sub for _key, (_path, subs) in V._LIST_HEIRS.items()
                for sub in subs if sub.sink is lst]
        check("R3-5 the panel destroyed, no subscription parked for it",
              lst.retired and M.NAME in s.window.destroyed and not dead,
              "%d parked" % len(dead))
    finally:
        V._LIST_HEIRS.clear()
        s.close()


@row("R3-6")
def _():
    """Review 3, 6: a regex holding a newline that matches on one line
    (an alternation): the header stays one line, the newline shown as
    \\n, and the caret on row 0's line previews row 0. Revert: the query
    written as it is."""
    s = Scene(press=False, needles={1: 2, 3: 1, 5: 3})
    try:
        query = "needle|\nzzz"
        F._state(s.window).options = pdftext.Flags(True, False, False)
        field(s.window, query)
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 10)
        lst = s.lst()
        lines = s.panel().text.split("\n")
        s.focus(s.panel())
        at_row(s, 0)
        check("R3-6 a newline in the query: one header line, row 0 on its "
              "line and previewed", lines[0] == 'Find All  "needle|\\nzzz"  '
              "in fake doc.pdf  [regex]" and lst.rows[0].text in lines[2]
              and s.v._previewed is not None
              and s.v._previewed[1] == lst.rows[0].page, repr(lines[:3]))
    finally:
        field(s.window, "needle")
        s.close()


@row("r05")
def _():
    """Review 3's gap r05: Escape puts back only into the version the
    anchor was taken in -- after a reload of the same file (doc_gen moved)
    it only closes. Revert: the doc_gen gate removed."""
    s = Scene()
    try:
        s.view.set_viewport_position((0.0, 1234.0))
        s.focus(s.panel())
        at_row(s, 1)
        at_row(s, 3)
        moved = s.view.viewport_position()
        s.v.doc_gen += 1                    # a Reload of the same file
        P.PdfPaneMatchesEscapeCommand(s.panel()).run(None)
        check("r05 Escape after a reload: closes, puts nothing back",
              s.view.viewport_position() == moved and s.window.panel is None,
              "%s -> %s" % (moved, s.view.viewport_position()))
    finally:
        s.close()


@row("r07")
def _():
    """Review 3's gap r07: Enter on a covered PDF brings it forward before
    it scrolls (a covered view does not move). Revert: brought forward
    after the follow."""
    s = Scene()
    try:
        other = PdfTab()
        s.window.add(other)
        s.focus(s.panel())
        at_row(s, 3)
        y = s.view.viewport_position()
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        check("r07 Enter: the PDF forward, then scrolled to the match",
              s.view.id() in s.window.selected[0]
              and s.view.viewport_position() != y,
              "%s -> %s" % (y, s.view.viewport_position()))
    finally:
        s.close()


@row("r20")
def _():
    """Review 3's gap r20: the PDF changed while shown, with the search on
    another word: the list goes inert -- its header says the PDF changed
    and a row previews nothing. Revert: not marked inert."""
    s = Scene(needles={p: 1 for p in range(10)}, n_pages=10)
    try:
        lst = s.lst()
        s.v.start_search("hay")
        settle(s.v, lambda: s.v.search is not None, 5)
        new_version(s.v)
        s.v._lists_reclaimed()
        pump(s.v, 0.2)
        s.focus(s.panel())
        y = s.view.viewport_position()
        at_row(s, 4)
        check("r20 inert: the header says the PDF changed, no preview",
              lst.inert and "the PDF changed" in lst._head_text()
              and s.view.viewport_position() == y, lst._head_text())
    finally:
        s.close()


@row("r25")
def _():
    """Review 3's gap r25: the double-click hook takes drag_select by
    words only; a single click's drag_select is Sublime's. Revert: the
    `by` test removed."""
    s = Scene()
    try:
        panel = sublime.fresh(s.panel())
        single = listener.on_text_command(panel, "drag_select",
                                          {"event": {"x": 1, "y": 1}})
        double = listener.on_text_command(panel, "drag_select",
                                          {"by": "words",
                                           "event": {"x": 1, "y": 1}})
        check("r25 a single click is Sublime's, a double-click follows",
              single is None and double == ("pdf_pane_matches_follow", {}),
              "%r / %r" % (single, double))
    finally:
        s.close()


@row("r27")
def _():
    """Review 3's gap r27: the panel wears the PdfPane Matches syntax,
    found by find_resources. Revert: no syntax assigned."""
    s = Scene()
    try:
        check("r27 the syntax assigned", (s.panel().syntax or "").endswith(
            "/PdfPane Matches.sublime-syntax"), repr(s.panel().syntax))
    finally:
        s.close()


@row("r30")
def _():
    """Review 3's gap r30: an inert list (the PDF changed under another
    search), then the list's word searched and Find All: the same list is
    re-listed on the new version. Revert: an inert list not re-listed (a
    new one replaces it)."""
    s = Scene(needles={p: 1 for p in range(10)}, n_pages=10)
    try:
        lst = s.lst()
        s.v.start_search("hay")
        settle(s.v, lambda: s.v.search is not None, 5)
        new_version(s.v)
        s.v._lists_reclaimed()
        pump(s.v, 0.2)
        inert = lst.inert
        s.v.start_search("needle")
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 10)
        check("r30 Find All on the inert list: re-listed on the new version",
              inert and s.lst() is lst and not lst.inert
              and lst.identity.claim == s.v.claim and len(lst.rows) == 10,
              "same=%s rows=%d" % (s.lst() is lst, len(lst.rows)))
    finally:
        s.close()


@row("r31")
def _():
    """Review 3's gap r31: no link lookups while the panel is hidden; they
    start when it is shown. Revert: lookups at every poll."""
    s = Scene()
    try:
        look = Lookups(s.v).install()
        s.focus(s.view)
        s.window.run_command("hide_panel", {"panel": M.PANEL})
        M.tick()
        hidden = list(look.asked)
        s.window.run_command("show_panel", {"panel": M.PANEL})
        M.tick()
        check("r31 hidden: nothing looked up; shown: looked up",
              hidden == [] and look.asked, "%s / %s" % (hidden, look.asked))
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


@row("r35")
def _():
    """Review 3's gap r35: Escape puts the cursor back only into the
    session the anchor was taken under; after a new search the new
    session's cursor stays. Revert: the cursor put into whatever session
    is live."""
    s = Scene()
    try:
        s.v.search.cursor = None
        s.focus(s.panel())
        at_row(s, 1)
        at_row(s, 3)
        s.v.start_search("needle")
        settle(s.v, lambda: s.v._pending_step is None, 5)
        cursor = s.v.search.cursor
        P.PdfPaneMatchesEscapeCommand(s.panel()).run(None)
        check("r35 Escape after a new search: its cursor untouched",
              cursor is not None and s.v.search.cursor == cursor,
              "%s -> %s" % (cursor, s.v.search.cursor))
    finally:
        s.close()


@row("r39")
def _():
    """Review 3's gap r39: Find All lists with the find panel's flags:
    whole word "needl" finds nothing where a plain search finds 7. Revert:
    the flags not passed to the search."""
    s = Scene(flags=pdftext.Flags(whole_word=True), press=False)
    try:
        field(s.window, "needl")
        F.act(s.window, "all")
        settle(s.v, s.finished, 10)
        lst = s.lst()
        check("r39 whole word: no row, the header says so",
              lst is not None and lst.rows == []
              and lst.header.endswith("[whole word]")
              and lst.status.state == listing.DONE,
              repr(lst and lst.header))
    finally:
        field(s.window, "needle")
        s.close()


@row("r48")
def _():
    """Review 3's gap r48: the status phantoms escape the query: a '<' in
    it is &lt; in the foot's markup. Revert: the foot not escaped."""
    s = Scene(press=False)
    try:
        field(s.window, "a<b")
        F.act(s.window, "all")
        settle(s.v, s.finished, 10)
        foot = s.panel().phantom_info[s.lst().foot_id][1]
        check("r48 the foot escapes a query with '<'",
              'no match for &quot;a&lt;b&quot;' in foot and "a<b" not in foot, foot)
    finally:
        field(s.window, "needle")
        s.close()


@row("R4-1")
def _():
    """Review 4, N1: the not-in-front note leaves the foot once the PDF is
    in front. List._front_seen has three arms, each with its row: a view's
    activation -- he clicks its tab himself and comes back without moving
    (here); the poll, the PDF uncovered with no activation (N-a); a Find
    All from it -- on the same finished list (here, again()) or on a stale
    or inert one (N-b, open()). Reverts: not cleared at an activation; not
    cleared in again()."""
    for how in ("his click", "Find All again"):
        s = Scene()
        try:
            other = PdfTab()
            s.window.add(other)
            s.focus(other)
            s.focus(s.panel())
            at_row(s, 2)
            before = s.panel().phantom_info[s.lst().foot_id][1]
            s.focus(s.view)
            if how == "his click":
                s.focus(s.panel())
                caret_tick()
            else:
                F.act(s.window, "all")
                pump(s.v, 0.2)
            after = s.panel().phantom_info[s.lst().foot_id][1]
            check("R4-1 %s: the note goes once the PDF is in front" % how,
                  "not in front" in before and "not in front" not in after,
                  re.sub(r"<[^>]+>", " ", after))
        finally:
            s.close()


def covered(s):
    """The PDF covered by another tab of its group, a row previewed from
    the panel: the not-in-front note on the foot. The covering tab."""
    other = PdfTab()
    s.window.add(other)
    s.focus(other)
    s.focus(s.panel())
    at_row(s, 2)
    return other


def foot_of(s):
    return re.sub(r"<[^>]+>", " ",
                  s.panel().phantom_info[s.lst().foot_id][1])


@row("N-a")
def _():
    """R4-1's poll arm (review 5): the PDF uncovered with no activation (the
    covering tab closed in an unfocused group); the note stays until the
    Viewers' next poll, and goes at it. Revert: the poll's _front_seen
    removed -> the note stays."""
    s = Scene()
    try:
        other = covered(s)
        s.window.remove(other)
        s.window.selected[0] = {s.view.id()}
        before = foot_of(s)
        M.tick()
        after = foot_of(s)
        check("N-a uncovered with no activation: the note goes at the poll, "
              "not before", "not in front" in before
              and "not in front" not in after, after)
    finally:
        s.close()


@row("N-b")
def _():
    """Find All through the stale / inert branch of matches.open (a panel
    of an older version, listed again on show), from a Split View clone in
    sight in another group while the original stays covered: the sight
    check runs on the view asked from before the panel is shown, and the
    note is gone at Find All, before any poll. Showing the panel focuses
    it, and the panel's own activation checks too (measured: R1, its
    on_activated fires inside focus_view), so the order is what this row
    pins. Revert: no sight check on that branch -> the first check is the
    one inside show()."""
    s = Scene()
    try:
        covered(s)
        lst = s.lst()
        lst.inert = True
        clone = clone_of(s.window, s.view, group=1)
        s.focus(clone)
        stays = "not in front" in foot_of(s)
        calls = []
        real_seen, real_show = lst._front_seen, lst.show
        lst._front_seen = lambda: calls.append(
            ("seen", lst.pdf_view_id == clone.id())) or real_seen()
        lst.show = lambda: calls.append(("show", None)) or real_show()
        F.act(s.window, "all")
        sublime.drain()
        foot = foot_of(s) if s.lst().foot_id is not None else "(no foot)"
        check("N-b inert branch: the sight check on the clone before the "
              "panel is shown; the note gone at Find All, before the poll",
              stays and s.lst() is lst and calls[:2] == [("seen", True),
                                                        ("show", None)]
              and "not in front" not in foot, "%s %s" % (calls, foot))
    finally:
        s.close()


# Review 6's gap rows (G1-G4; G5 is listing_probe's I16 arm).

@row("G1")
def _():
    """After our save and a plugin reload, the adopted List's slot holds
    the build's time from the carry, and a declined-state header says it.
    [review 6: carried-built-restored] Revert: _identity_in dropping the
    carried build."""
    s = Scene()
    try:
        build = s.lst().identity.built
        our_save(s.v)
        new, _data = plugin_reload(s)
        pump(s.v, 0.3)
        link = label_of(new, s.v)
        check("G1 the carried build restored into the slot and its line",
              new is not None and new.identity.built == build
              and built_line(build) in link,
              "%s %r" % (new and new.identity.built,
                         link[link.find("source links"):][:50]))
    finally:
        s.close()


@row("G2")
def _():
    """The stale note's number is from the build: a sidecar 10 minutes
    older than the build, then our save 33 minutes later -- the header says
    10 minutes, not 43. [review 6: stale-note-number] Revert: the note's
    minutes from the PDF's mtime."""
    import types
    s = Scene()
    sidecar = os.path.join(TMP, "fake doc.synctex.gz")
    tex = os.path.join(TMP, "fake doc.tex")
    real = (V.synctex_tool, V.run_synctex)
    try:
        older = s.v.built_ns - 600 * 10 ** 9
        fake_sidecar(sidecar, s.v.n_pages(), ns=older)
        with open(tex, "w") as f:
            f.write("x\n")
        s.v.sync_usable = lambda: True
        s.v.has_sidecar = lambda: True
        s.v.sync_sidecar = sidecar
        V.synctex_tool = lambda: types.SimpleNamespace(mode="native",
                                                       argv=["synctex"])
        V.run_synctex = lambda spec, args, timeout=20: (
            "SyncTeX result begin\nOutput:x\nInput:%s\nLine:12\nColumn:-1\n"
            "SyncTeX result end\n" % tex, "")
        our_save(s.v, minutes=33)
        lst = s.lst()
        for _ in range(200):
            M.tick()
            pump(s.v, 0.02)
            if lst.sources:
                break
        head = lst._head_text()
        check("G2 the stale note counts from the build: 10 minutes",
              "SyncTeX data may be from an earlier build: 10 minutes older"
              in head, repr(head))
    finally:
        V.synctex_tool, V.run_synctex = real
        for path in (sidecar, tex):
            if os.path.exists(path):
                os.remove(path)
        s.close()


@row("G3")
def _():
    """The header rewritten in place by a rename, to a longer and then a
    shorter name: every row's start still begins its row's text, and the
    caret's row is the same row throughout. [review 6: retitle-rows]
    Revert: the rows' starts not shifted."""
    s = Scene()
    home = os.path.join(TMP, "fake doc.pdf")
    try:
        lst = s.lst()
        at_row_kept(s, 2)
        rows = [lst.row_at_caret()]
        ok = []
        for name in ("a much longer name for the renamed doc.pdf", "x.pdf"):
            followed, _new = renamed(s, name)
            text = s.panel().text
            ok.append(followed and all(
                text[start:].startswith("p. %d:" % (row.page + 1))
                for start, row in zip(lst.starts, lst.rows)))
            rows.append(lst.row_at_caret())
        check("G3 after each retitle: the starts begin their rows, the "
              "caret's row kept", all(ok) and rows == [2, 2, 2],
              "starts %s rows %s" % (ok, rows))
    finally:
        s.close()
        if not os.path.exists(home):
            os.rename(s.v.path, home)
        s.v.path = home


@row("G4")
def _():
    """A panel of an older version (hidden at a rebuild), then a rename,
    then Find All of the same word: the stale branch keys on the buffer,
    re-lists the same List on the new version, and the header names the
    renamed PDF. [review 6: stale-panel-then-rename] Revert: the stale
    branch keyed on the path."""
    s = Scene()
    home = os.path.join(TMP, "fake doc.pdf")
    try:
        lst = s.lst()
        s.window.run_command("hide_panel", {"panel": M.PANEL})
        new_version(s.v)
        s.v._lists_reclaimed()
        pump(s.v, 0.2)
        stale = lst.stale
        followed, _new = renamed(s, "renamed doc.pdf")
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 20)
        header = s.panel().text.split("\n")[0]
        check("G4 stale, renamed, Find All: the same List re-listed, the "
              "header renamed", stale and followed and s.lst() is lst
              and not lst.stale and lst.identity.claim == s.v.claim
              and lst.identity.path == s.v.path
              and header.endswith("in renamed doc.pdf"),
              "stale %s same %s %r" % (stale, s.lst() is lst, header))
    finally:
        s.close()
        if not os.path.exists(home):
            os.rename(s.v.path, home)
        s.v.path = home


@row("F5")
def _():
    """The SyncTeX check run from the .tex finds the open PDF's Viewer as
    forward search does (find_view, the own-name rule), not by the path's
    exact spelling: the tab spells the PDF `Fake Doc.pdf`, the .tex
    `fake doc.pdf`, one file to a folder that ignores case (names_the_pdf
    answering "same file", as on Windows and macOS); after our save the
    build's own sidecar reads fresh, against the Viewer's build. [review
    6, F5(a)] Revert: the Viewer found by the exact path string -> none
    found, the PDF's mtime, "STALE"."""
    from PdfPane.core import savenet
    import contextlib
    import io
    import types

    class TexTab(BufferView):
        def __init__(self, path):
            BufferView.__init__(self)
            self.path = path

        def file_name(self):
            return self.path

        def rowcol(self, point):
            return (self.text.count("\n", 0, point),
                    point - (self.text.rfind("\n", 0, point) + 1))

    s = Scene()
    sidecar = os.path.join(TMP, "fake doc.synctex.gz")
    tex = os.path.join(TMP, "fake doc.tex")
    real = (V.synctex_tool, V.run_synctex, savenet.names_the_pdf)
    home = os.path.join(TMP, "fake doc.pdf")
    try:
        savenet.names_the_pdf = lambda name, pdf, *a, **k: (
            "exact" if name == pdf else "same file"
            if name.lower() == pdf.lower() else "not")
        fake_sidecar(sidecar, s.v.n_pages(), ns=s.v.built_ns)
        with open(tex, "w") as f:
            f.write("x\n")
        our_save(s.v, minutes=33)
        forget_own_saves()                  # only the open Viewer can say
        spelled = os.path.join(TMP, "Fake Doc.pdf")
        s.v.path = spelled                  # the tab's spelling of it
        s.view.settings().set("pdf_pane_path", spelled)
        V.synctex_tool = lambda: types.SimpleNamespace(mode="native",
                                                       argv=["synctex"])
        V.run_synctex = lambda spec, args, timeout=20: ("", "")
        source = TexTab(tex)
        source.settings().set("pdf_pane_pdf", home)
        s.window.add(source, select=False)
        texts = []
        command = P.PdfPaneSynctexStatusCommand(s.window)
        command._show = texts.append
        with contextlib.redirect_stdout(io.StringIO()):
            command._collect(source)
        sublime.drain()
        lines = [line.strip() for text in texts for line in text.splitlines()
                 if "STALE" in line or line.strip().startswith("fresh")]
        chosen = [line.strip() for text in texts for line in text.splitlines()
                  if "chosen:" in line]
        check("F5 the check from the .tex: fresh against the open Viewer's "
              "build", lines == ["fresh: nothing shows it is another "
                                 "build's"]
              and chosen and chosen[0].endswith("fake doc.pdf"),
              repr((lines, chosen)))
    finally:
        V.synctex_tool, V.run_synctex, savenet.names_the_pdf = real
        s.v.path = home
        s.view.settings().set("pdf_pane_path", home)
        for path in (sidecar, tex):
            if os.path.exists(path):
                os.remove(path)
        s.close()


@row("R4-2")
def _():
    """Review 4's gap (eb5c348's sink filter): Find All for "needle", then
    for "hay" in the same window while the first still reads on a slow
    document. The old list retires after the new one subscribed under
    the same token; the new list reads to its end. Revert: list_release
    without the sink filter (the retiring list takes the new one's
    subscription with it)."""
    s = Scene(press=False, needles={p: 1 for p in range(40)}, n_pages=40)
    try:
        s.backend.delay = 0.03
        field(s.window, "needle")
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and len(s.lst().rows) > 2,
               20)
        first = s.lst()
        field(s.window, "hay")
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not first, 10)
        done = settle(s.v, s.finished, 40)
        new = s.lst()
        sub = s.v.list_subscription(new.token)
        check("R4-2 a second Find All while the first reads: the new list "
              "reads to its end", done and first.retired
              and sub is not None and sub.sink is new,
              "finished=%s state=%s rows=%d" % (
                  done, new.status and new.status.state, len(new.rows)))
    finally:
        field(s.window, "needle")
        s.close()


# ----------------------------------------------------------------------
# One source for identity (design v3.6, v3.7: 0.1, rows I1-I18)
# ----------------------------------------------------------------------

def subs_of(lst):
    """I2's invariant (ID-9): every subscription of `lst` across every
    Viewer and the parked heirs; there is at most one, and it reads the
    List's own slot. (ok, count)."""
    subs = [sub for v in list(V.VIEWERS.values())
            for sub in v._lists.values() if sub.sink is lst]
    subs += [sub for _path, parked in V._LIST_HEIRS.values()
             for sub in parked if sub.sink is lst]
    return (len(subs) <= 1 and all(sub.identity is lst.identity
                                   for sub in subs)), len(subs)


def our_save(v, minutes=60):
    """Our own text-free save of his marks, `minutes` after the build: the
    file's mtime moves on, and the save claims it (review 5's r5b)."""
    st = os.stat(v.path)
    later = st.st_mtime_ns + minutes * 60 * 10 ** 9
    os.utime(v.path, ns=(later, later))
    v._claim(os.stat(v.path), by_save=True, text_kept=True)


def plugin_reload(s):
    """L16's simulation: the panel lists carried as JSON, the generation's
    Viewer lets go, the next generation draws them; the List adopted at
    the poll. The new List."""
    data = V._require_plain(M.carry_out(), "matches")
    M.shutdown()
    for lst in [s.lst()] if s.lst() is not None else []:
        s.v.list_close(lst.token)
    s.v.list_close("panel:%d" % s.window.id())
    M.carry_in(json.loads(json.dumps(data)))
    M.tick()
    return M._LISTS.get(s.window.id()), data


@row("I1")
def _():
    """Review 5's r5b: a done list; our own text-free save; Find All for
    the same word: the same List, not retired, nothing read, the caret on
    its row, the rows untouched, the subscription's claim the Viewer's.
    Revert: the save mover not moving the slot -> a new List, pages read
    again from page 1, the caret lost."""
    s = Scene()
    try:
        lst = s.lst()
        s.focus(s.panel())
        at_row(s, 3)
        line = s.panel().caret_line()
        rows = list(lst.rows)
        reads = len(s.backend.xml_pages())
        our_save(s.v)
        sub = s.v.list_subscription(lst.token)
        s.focus(s.view)
        F.act(s.window, "all")
        pump(s.v, 0.3)
        check("I1 after our save, Find All: the same List, nothing read, "
              "the caret and rows kept", s.lst() is lst and not lst.retired
              and len(s.backend.xml_pages()) == reads
              and s.panel().caret_line() == line and lst.rows == rows,
              "same=%s read=%d line %d -> %d" % (
                  s.lst() is lst, len(s.backend.xml_pages()) - reads, line,
                  s.panel().caret_line()))
        check("I1 the subscription's claim is the Viewer's",
              sub is not None and sub.sink.identity.claim == s.v.claim,
              repr(sub and sub.identity.claim))
    finally:
        s.close()


@row("I2")
def _():
    """The subscription has no identity of its own: after creation and
    after each mover, sub.identity is the List's slot, and at most one
    subscription of the List exists across every Viewer and the parked
    heirs (ID-9). Movers here: our save, a reload of the unchanged file, a
    rebind, a plugin reload, resume, a path change; the hand-over is
    listing_probe's L22 (a real heir). Revert: a copy given to the
    Subscription -> `is` fails after the first mover."""
    check("I2 a Subscription has no identity slot",
          "identity" not in listing.Subscription.__slots__,
          repr(listing.Subscription.__slots__))
    s = Scene(press=False, needles={p: 1 for p in range(40)}, n_pages=40)
    seen = []

    def after(what, lst):
        ok, n = subs_of(lst)
        sub = s.v.list_subscription(lst.token)
        seen.append((what, ok and n == 1 and sub is not None
                     and sub.identity is lst.identity, n))
    try:
        s.find_all()
        lst = s.lst()
        after("creation", lst)
        our_save(s.v)
        after("our save", lst)
        s.v.doc_gen += 1
        s.v._claim(os.stat(s.v.path))
        s.v._lists_reclaimed()
        after("unchanged reload", lst)
        s.v.clear_search()
        s.v.start_search("needle")
        settle(s.v, lambda: s.v.search is not None, 5)
        s.focus(s.view)
        F.act(s.window, "all")
        pump(s.v, 0.2)
        after("rebind", lst)
        new, _data = plugin_reload(s)
        after("plugin reload", new)
        # Resume: a reading list stopped by a search change, then Find All.
        s.backend.delay = 0.02
        new.retire(destroy=True)
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None
               and 3 < len(s.lst().rows) < 30, 20)
        lst = s.lst()
        s.v.start_search("hay")
        pump(s.v, 0.1)
        s.v.start_search("needle")
        settle(s.v, lambda: s.v.search is not None, 5)
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 30)
        after("resume", lst)
        if hasattr(s.v, "set_path"):
            s.v.set_path(s.v.path)
            after("path", lst)
        bad = [(what, n) for what, ok, n in seen if not ok]
        check("I2 one subscription, reading the List's slot, after every "
              "mover", not bad and len(seen) >= 6, repr(bad or seen))
    finally:
        s.close()


@row("I3")
def _():
    """A rebind (Find All on a finished list under a new session of the
    same query and flags): live and the same list from one value; a
    preview sets the cursor; nothing read. Revert: list_rebind not moving
    the slot -> not live."""
    s = Scene()
    try:
        lst = s.lst()
        s.v.clear_search()
        s.v.start_search("needle")
        settle(s.v, lambda: s.v._pending_step is None, 5)
        pump(s.v, 0.2)                  # the new session's own walk
        reads = len(s.backend.xml_pages())
        s.focus(s.view)
        F.act(s.window, "all")
        pump(s.v, 0.3)
        sub = s.v.list_subscription(lst.token)
        session = s.v.search
        check("I3 rebind: live and the same list, from one value",
              s.lst() is lst and s.v.list_live(lst.token)
              and lst.same(s.v, session.query, session.flags)
              and sub.identity is lst.identity
              and len(s.backend.xml_pages()) == reads,
              "live=%s same=%s read=%d" % (
                  s.v.list_live(lst.token),
                  lst.same(s.v, session.query, session.flags),
                  len(s.backend.xml_pages()) - reads))
        s.focus(s.panel())
        at_row(s, 1)
        at_row(s, 2)
        target = lst.rows[2]
        check("I3 a preview sets the new session's cursor",
              session.cursor == (target.page, target.ordinal),
              repr(session.cursor))
    finally:
        s.close()


@row("I4")
def _():
    """A plugin reload after our own save: the carry writes the moved claim
    and the unmoved build from the slot; adopted rows-valid (not CHANGED);
    Find All again reads nothing. Revert: the carry's identity not from the
    slot's built -> the build says the save's time; the save mover not
    moving the slot -> CHANGED, re-listed."""
    s = Scene()
    try:
        built = s.lst().identity.built
        our_save(s.v)
        new, data = plugin_reload(s)
        carried = data[str(s.window.id())]["identity"]
        check("I4 the carry: the moved claim, the build unmoved",
              carried["claim"] == list(s.v.claim) and carried["built"] ==
              built and built != s.v.claim[0], repr(carried))
        reads = len(s.backend.xml_pages())
        check("I4 adopted rows-valid, not CHANGED",
              new is not None and new.sub is not None
              and s.v.list_subscription(new.token) is new.sub
              and new.status.state == listing.DONE and not new.stale
              and not new.inert, repr(new and new.status))
        s.focus(s.view)
        F.act(s.window, "all")
        pump(s.v, 0.3)
        check("I4 Find All again: the same list, nothing read",
              s.lst() is new and len(s.backend.xml_pages()) == reads,
              "read %d" % (len(s.backend.xml_pages()) - reads))
    finally:
        s.close()


@row("I6")
def _():
    """A reload of the unchanged file: only doc_gen moves; the list is live
    again after Find All. Revert: _lists_reclaimed not moving doc_gen ->
    live false for good."""
    s = Scene()
    try:
        lst = s.lst()
        before = lst.identity
        s.v.doc_gen += 1                    # the reload's new document
        s.v._claim(os.stat(s.v.path))
        s.v._lists_reclaimed()
        check("I6 an unchanged reload moves doc_gen only",
              lst.identity == before._replace(doc_gen=s.v.doc_gen),
              "%r -> %r" % (before[4:6], lst.identity[4:6]))
        s.focus(s.view)
        F.act(s.window, "all")
        pump(s.v, 0.3)
        check("I6 live again after Find All", s.lst() is lst
              and s.v.list_live(lst.token), "")
    finally:
        s.close()


def run_of(view, lst, index):
    """Row `index`'s link run as written in `view` (24 characters), or None
    when the row has no room for one."""
    at = lst._column(index, view)
    if at is None:
        return None
    return view.substr(sublime.Region(at, at + M.LINK_WIDTH))


def underlined(view, lst, index):
    """The texts underlined as row `index`'s link in `view`."""
    key = lst.link_keys.get(index)
    if key is None:
        return []
    return [view.substr(region) for region in view.get_regions(key)
            if view.rowcol(region.a)[0] - M.List.FIRST_ROW_LINE == index]


def plant(lst, index, answer):
    """A lookup's answer for row `index`, written as a lookup writes it."""
    lst.sources[index] = answer
    lst._write_links([index])


def link_point(view, lst, index):
    """A point inside row `index`'s link text."""
    return lst._column(index, view) + 1


def double_click(view, point):
    """A double-click whose second press lands on `point` (rig Q-LC): the
    hook's answer for drag_select {by: words}, and the command it swaps
    in, run. Returns the hook's answer."""
    instead = listener.on_text_command(
        sublime.fresh(view), "drag_select",
        {"by": "words", "event": {"x": point, "y": 0}})
    if instead and instead[0] == "pdf_pane_matches_open":
        P.PdfPaneMatchesOpenCommand(view).run(None, **instead[1])
    elif instead and instead[0] == "pdf_pane_matches_follow":
        P.PdfPaneMatchesFollowCommand(view).run(None)
    return instead


def link_calls(view):
    """(link texts written, link regions added) in `view` so far (P14)."""
    return (getattr(view, "link_writes", 0), getattr(view, "link_adds", 0))


def head_foot(view):
    """The header's and the foot's phantom texts, tags stripped."""
    return [re.sub(r"<[^>]+>", "", content).replace("&nbsp;", " ")
            for key in (M.HEAD_KEY, M.FOOT_KEY)
            for _i, _at, content, _nav in view.phantoms(key)]


def label_of(lst, v, index=0):
    """What a list says of its links' build outside `claimed` (the
    declined state): its header and foot texts (C73, v3.12: the ID-1
    guards check that line, I7, B1, B4, B10), a found source planted."""
    lst.sources[index] = ("source", os.path.join(TMP, "ch 1", "trees.tex"),
                          12, 1, False)
    real = v.reading_state
    v.reading_state = lambda: "changed"
    try:
        return " | ".join((lst._head_text(), lst._foot_text()))
    finally:
        v.reading_state = real


def built_line(when_ns):
    """The header/foot line of the build at `when_ns` (C73)."""
    return "source links: from the build of %s" % M._when(when_ns)


def listed_now(s, query, flags=pdftext.PLAIN):
    """Find All for `query` with `flags` from the PDF tab: the List."""
    field(s.window, query)
    F._state(s.window).options = flags
    s.v.start_search(query, flags)
    settle(s.v, lambda: s.v._pending_step is None, 5)
    s.focus(s.view)
    F.act(s.window, "all")
    settle(s.v, s.finished, 20)
    return s.lst()


@row("I7")
def _():
    """The label after our own save (ID-1): the links of a list that
    existed at the save, of one created after it (another word, a toggled
    flag) and after a FreeText save (not text-kept) all say the build's
    time, not the save's; after a re-list because the PDF changed, the new
    build's. [the attack's id_built.py: build 15:12, save 16:12.] The
    resumed list's arm is I11. Revert: creation reading the claim's mtime
    again -> the new list says the save's time."""
    s = Scene()
    try:
        build = s.v.built_ns            # the scene's file may be a save
        want = built_line(build)
        before = s.lst()
        our_save(s.v)
        saved = built_line(s.v.claim[0])
        labels = {"at the save": label_of(before, s.v)}
        labels["another word"] = label_of(listed_now(s, "hay"), s.v)
        labels["a toggled flag"] = label_of(
            listed_now(s, "needle", pdftext.Flags(case=True)), s.v)
        s.v.doc_gen += 1                    # a Reload of the unchanged file
        s.v._claim(os.stat(s.v.path))
        s.v._lists_reclaimed()
        labels["after a Reload of the unchanged file"] = label_of(
            listed_now(s, "hay"), s.v)
        st = os.stat(s.v.path)
        later = st.st_mtime_ns + 60 * 10 ** 9
        os.utime(s.v.path, ns=(later, later))
        s.v._claim(os.stat(s.v.path), by_save=True, text_kept=False)
        labels["after a FreeText save"] = label_of(
            listed_now(s, "needle"), s.v)
        bad = {k: v for k, v in labels.items() if want not in v}
        check("I7 every list after our save labels the build's time",
              not bad and saved != want, "want %s, not %s: %r"
              % (want, saved, bad))
        s.window.panel = M.PANEL            # shown: a change re-lists it
        lst = s.lst()
        new_version(s.v)
        s.v._lists_reclaimed()
        settle(s.v, s.finished, 20)
        check("I7 a re-list after the PDF changed: the new build's time",
              s.lst() is lst and lst.identity.built == s.v.claim[0]
              and lst.identity.built != build,
              "%s vs claim %s" % (lst.identity.built, s.v.claim[0]))
    finally:
        field(s.window, "needle")
        F._state(s.window).options = pdftext.PLAIN
        s.close()


@row("I11")
def _():
    """Resume (ID-2): a reading list stops on a search change; our own
    save; the same word searched again and Find All: the same List,
    move_identity moved viewer, doc_gen and search_gen and nothing else;
    claim, built, buffer, path, query, flags as they were; it continues
    from its frontier, and its links say the build's time (I7's resumed
    arm). [the attack's id_resume.py] Revert: resume through a value made
    afresh (_set_identity) -> no move recorded. (With the build's time on
    the Viewer, ID-1, a value made afresh has the same fields: the spy is
    what tells.)"""
    s = Scene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None
               and 5 < len(s.lst().rows) < 40, 20)
        lst = s.lst()
        build = lst.identity.built
        s.v.start_search("hay")
        pump(s.v, 0.2)
        stopped = lst.status.state == listing.STOPPED
        our_save(s.v)
        kept = lst.identity
        frontier = s.v.list_subscription(lst.token)
        frontier = frontier.frontier if frontier is not None else \
            lst.status.frontier
        moves = []
        real = lst.move_identity
        lst.move_identity = lambda **changes: moves.append(
            sorted(changes)) or real(**changes)
        s.v.start_search("needle")
        settle(s.v, lambda: s.v._pending_step is None, 5)
        before = len(s.backend.reads)
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 30)
        listed = [p for form, first, last in s.backend.reads[before:]
                  if form == "xml" for p in range(first, last + 1)]
        ident = lst.identity
        check("I11 resume: the same List, moved viewer, doc_gen, "
              "search_gen only", stopped and s.lst() is lst
              and ["doc_gen", "search_gen", "viewer"] in moves
              and ident.viewer is s.v and ident.doc_gen == s.v.doc_gen
              and ident.search_gen == s.v.search_gen,
              "stopped=%s moves=%s" % (stopped, moves))
        check("I11 claim, built, buffer, path, query, flags unchanged",
              all(getattr(ident, f) == getattr(kept, f) for f in (
                  "claim", "built", "buffer", "path", "query", "flags"))
              and ident.built == build and ident.claim == s.v.claim,
              repr([f for f in kept._fields
                    if getattr(ident, f) != getattr(kept, f)]))
        check("I11 it continues from its frontier, 60 rows",
              len(lst.rows) == 60 and listed and min(listed) >= frontier,
              "frontier %d, read from %s" % (frontier, min(listed)
                                             if listed else None))
        check("I7 a resumed list's link says the build's time",
              built_line(build) in label_of(lst, s.v),
              label_of(lst, s.v))
    finally:
        s.close()


@row("I18")
def _():
    """No claim (the file gone, _claim(None)): a list created then has
    built None and draws no `source links: from the build of ...` line;
    nothing raises.
    Revert: `built` taken whatever the claim -> a label on rows of no
    file's build."""
    s = Scene(press=False)
    try:
        s.v._claim(None)
        s.focus(s.view)
        F.act(s.window, "all")
        pump(s.v, 0.3)
        lst = s.lst()
        html_ = label_of(lst, s.v) if lst is not None else ""
        check("I18 no claim: built None, no build label",
              lst is not None and lst.identity.claim is None
              and lst.identity.built is None
              and "source links: from the build of" not in html_,
              repr(lst and lst.identity.built))
    finally:
        s.close()


def same_again(s, lst, reads, line, label):
    """Find All for the same word from the PDF: the same List, nothing
    read, the caret on its line (I12-I14)."""
    s.focus(s.view)
    F.act(s.window, "all")
    pump(s.v, 0.3)
    check(label, s.lst() is lst and not lst.retired
          and len(s.backend.xml_pages()) == reads
          and s.panel().caret_line() == line,
          "same=%s read=%d line %d -> %d" % (
              s.lst() is lst, len(s.backend.xml_pages()) - reads, line,
              s.panel().caret_line()))


def at_row_kept(s, index=3):
    """The caret on row `index`; (pages read so far, its line)."""
    s.focus(s.panel())
    at_row(s, index)
    return len(s.backend.xml_pages()), s.panel().caret_line()


def renamed(s, name):
    """The PDF renamed under its tab, and the tab following it."""
    new = os.path.join(os.path.dirname(s.v.path), name)
    os.rename(s.v.path, new)
    return V.follow_rename(s.view, new), new


@row("I12")
def _():
    """A rename (follow_rename): Find All for the same word gives the same
    List (the buffer is the same PDF), reads nothing, keeps the caret; the
    header's file name follows (the path mover), the rows, outlines and
    links staying on their lines. [the attack's id_path.py] Revert: the
    path compared in same_list -> a new List, pages read again."""
    s = Scene(sidecar=True)
    try:
        lst = s.lst()
        reads, line = at_row_kept(s)
        plant(lst, 2, ("source", "/a/b.tex", 7, 1, False))
        row_text = s.panel().text.split("\n")[2 + 2]
        followed, new = renamed(s, "renamed doc.pdf")
        lines = s.panel().text.split("\n")
        outline = s.panel().regions[M.REGION_PREFIX + "1"][2]
        check("I12 the header follows the rename; rows, outlines and links "
              "stay on their lines", followed and lst.identity.path == new
              and lines[0].endswith("in renamed doc.pdf")
              and lines[2 + 2] == row_text
              and s.panel().text[outline[0]:outline[1]] == "needle"
              and underlined(s.panel(), lst, 2) == ["b.tex:7"]
              and s.panel().caret_line() == line, repr(lines[0]))
        same_again(s, lst, reads, line,
                   "I12 rename: Find All gives the same List, reads nothing")
    finally:
        s.close()
        if os.path.exists(os.path.join(TMP, "renamed doc.pdf")):
            os.rename(os.path.join(TMP, "renamed doc.pdf"),
                      os.path.join(TMP, "fake doc.pdf"))


@row("I13")
def _():
    r"""A case adopt (own_name, the filesystem's "same file" answer as
    Windows and macOS give it) and a drive letter's case (`c:\` against
    `C:\`, savenet.names_the_pdf through ntpath): Find All gives the same
    List. [the attack's id_path.py, id_drive.py] Revert: as I12."""
    from PdfPane.core import savenet
    real = savenet.names_the_pdf
    for arm in ("case adopt", "drive letter"):
        s = Scene()
        try:
            lst = s.lst()
            reads, line = at_row_kept(s)
            if arm == "case adopt":
                savenet.names_the_pdf = lambda name, pdf, *a, **k: \
                    "same file"
                spelled = s.v.path.replace("fake doc", "Fake Doc")
                adopted = V.own_name(s.view, spelled, s.v.path)
            else:
                class Entries(list):
                    def __enter__(self): return self
                    def __exit__(self, *a): return False

                class Entry:
                    def __init__(self, name): self.name = name

                def scandir(parent):
                    return Entries([Entry("Users"), Entry("paper.pdf"),
                                    Entry("Franz"), Entry("thesis")])
                upper = r"C:\Users\Franz\thesis\paper.pdf"
                spelled = r"c:\Users\Franz\thesis\paper.pdf"
                answer = real(spelled, upper, path=ntpath, scandir=scandir,
                              lexists=lambda p: True)
                savenet.names_the_pdf = lambda name, pdf, *a, **k: real(
                    name, pdf, path=ntpath, scandir=scandir,
                    lexists=lambda p: True)
                s.v.path = upper            # the tab as Windows named it
                lst.move_identity(path=upper)
                adopted = V.own_name(s.view, spelled, upper)
                check("I13 ntpath: a drive letter's case is the same file",
                      answer == "same file", repr(answer))
            check("I13 %s: adopted, the list's path follows" % arm,
                  adopted == spelled and s.v.path == spelled
                  and lst.identity.path == spelled, repr(adopted))
            same_again(s, lst, reads, line,
                       "I13 %s: Find All gives the same List" % arm)
        finally:
            savenet.names_the_pdf = real
            s.v.path = os.path.join(TMP, "fake doc.pdf")
            s.close()


@row("I14")
def _():
    """A rename, then a plugin reload: list_adopt keys on the buffer and
    adopts (not CHANGED); the panel is not re-listed. Two arms: the rename
    before the reload (the path mover moved the list's path first), and a
    rename between the carry and the adoption (the carried list is not
    subscribed, so its path is the old one). Revert: the adoption refused
    by its path against the Viewer's -> told CHANGED, re-listed."""
    for arm in ("before the reload", "between carry and adoption"):
        s = Scene()
        try:
            if arm == "before the reload":
                followed, new = renamed(s, "renamed doc.pdf")
            reads = len(s.backend.xml_pages())
            s.window.panel = M.PANEL        # shown: a CHANGED re-lists now
            data = V._require_plain(M.carry_out(), "matches")
            M.shutdown()
            s.v.list_close("panel:%d" % s.window.id())
            M.carry_in(json.loads(json.dumps(data)))
            if arm != "before the reload":
                followed, new = renamed(s, "renamed doc.pdf")
            M.tick()
            lst = M._LISTS.get(s.window.id())
            pump(s.v, 0.3)
            check("I14 rename %s: adopted, not CHANGED, nothing read" % arm,
                  followed and lst is not None and lst.sub is not None
                  and s.v.list_subscription(lst.token) is lst.sub
                  and lst.status.state == listing.DONE and not lst.stale
                  and not lst.inert and len(s.backend.xml_pages()) == reads,
                  "%s read=%d" % (lst and lst.status and lst.status.state,
                                  len(s.backend.xml_pages()) - reads))
            if arm != "before the reload":
                # The adoption moved the carried path to the Viewer's, and
                # the header with it (review 6, F1); and Find All of the
                # same word finds the same list.
                header = s.panel().text.split("\n")[0]
                check("I14 the adoption moves the path: the slot and the "
                      "header name the renamed PDF",
                      lst.identity.path == s.v.path
                      and header.endswith("in renamed doc.pdf"), repr(header))
                s.focus(s.view)
                F.act(s.window, "all")
                pump(s.v, 0.3)
                check("I14 then Find All: the same List, nothing read",
                      s.lst() is lst and lst.identity.path == s.v.path
                      and len(s.backend.xml_pages()) == reads,
                      "same=%s read=%d" % (s.lst() is lst,
                                           len(s.backend.xml_pages())
                                           - reads))
        finally:
            s.close()
            if os.path.exists(os.path.join(TMP, "renamed doc.pdf")):
                os.rename(os.path.join(TMP, "renamed doc.pdf"),
                          os.path.join(TMP, "fake doc.pdf"))


@row("I15")
def _():
    """Save As (flush_pending's `into`, then the save's claim): the list's
    path moves through Viewer.set_path, `built` stays, the claim moves,
    and Find All gives the same list. Revert: `self.path = into` again ->
    the list keeps the old path in its header."""
    import types
    s = Scene()
    try:
        lst = s.lst()
        before = lst.identity
        reads, line = at_row_kept(s)
        into = os.path.join(TMP, "a copy.pdf")
        shutil.copy(s.v.path, into)
        later = os.stat(into).st_mtime_ns + 3600 * 10 ** 9
        os.utime(into, ns=(later, later))
        done = types.SimpleNamespace(records=[], changed=set(), added={},
                                     orphans=[],
                                     removed=set(), sent={"remove": [],
                                                          "edit": [],
                                                          "add": []})
        s.v.flush_pending(into=into, made=(None, (0, [], [], done, [])))
        ident = lst.identity
        check("I15 Save As: the path moved, built kept, claim moved",
              s.v.path == into and ident.path == into
              and ident.built == before.built
              and ident.claim == s.v.claim and ident.claim != before.claim
              and s.panel().text.split("\n")[0].endswith("in a copy.pdf"),
              repr((ident.path, ident.built == before.built)))
        same_again(s, lst, reads, line,
                   "I15 Save As: Find All gives the same List")
    finally:
        s.close()
        s.v.path = os.path.join(TMP, "fake doc.pdf")


@row("S11")
def _():
    """Staleness against the build (ID-6): after our own marks save, the
    build's own sidecar is not stale -- the list's header has no note and
    its links are not dim, and master's inverse search says no "SyncTeX
    data is ... older"; after a real rebuild of the PDF with no new
    sidecar, both warn. [the attack's id_stale.py: (True, 1980.0) before]
    Revert: staleness against the PDF's current mtime."""
    import types
    s = Scene()
    sidecar = os.path.join(TMP, "fake doc.synctex.gz")
    tex = os.path.join(TMP, "fake doc.tex")
    real = (V.synctex_tool, V.run_synctex)
    edit_out = ("SyncTeX result begin\nOutput:x\nInput:%s\nLine:12\n"
                "Column:-1\nSyncTeX result end\n" % tex)

    def looked_up(lst):
        for _ in range(200):
            M.tick()
            pump(s.v, 0.02)
            if lst.sources:
                return True
        return False

    def inverse():
        found = s.v._lookup_source(0, 10.0, 10.0)
        s.v._inverse_done(*found[1:])
        return found[4], s.view._st.get("pdfpane_sync") or ""

    try:
        build = s.v.built_ns
        fake_sidecar(sidecar, s.v.n_pages(), ns=build)
        with open(tex, "w") as f:
            f.write("x\n")
        s.v.sync_usable = lambda: True
        s.v.has_sidecar = lambda: True
        s.v.sync_sidecar = sidecar
        V.synctex_tool = lambda: types.SimpleNamespace(mode="native",
                                                       argv=["synctex"])
        V.run_synctex = lambda spec, args, timeout=20: (edit_out, "")
        our_save(s.v, minutes=33)
        lst = s.lst()
        answered = looked_up(lst)
        stale, line = inverse()
        check("S11 after our save: no stale note, links not dim, inverse "
              "search does not warn", answered and "stale" not in lst.notes
              and lst.link_scope == M.LINK_SCOPE
              and not stale and "older" not in line and "fake doc.tex:12"
              in line, "%r | %r" % (lst._head_text(), line))
        s.window.panel = M.PANEL            # shown: the rebuild re-lists
        new_version(s.v)                    # a real rebuild, no new sidecar
        s.v._lists_reclaimed()
        settle(s.v, s.finished, 20)
        answered = looked_up(lst)
        stale, line = inverse()
        check("S11 after a real rebuild with no new sidecar: both warn",
              answered and "older than the PDF" in lst._head_text()
              and lst.link_scope == M.LINK_DIM_SCOPE
              and stale and "older than the PDF" in line,
              "%r | %r" % (lst._head_text(), line))
    finally:
        V.synctex_tool, V.run_synctex = real
        for path in (sidecar, tex):
            if os.path.exists(path):
                os.remove(path)
        s.close()


# ----------------------------------------------------------------------
# The build's time across a close (design v3.8/v3.9, rule 0.7, rows B1-B13)
# ----------------------------------------------------------------------

class Sync:
    """A SyncTeX setup for a Scene's PDF: a sidecar at `sidecar_ns`, a
    .tex, the tool stubbed (an edit answers the .tex's line 12). The three
    checks that say a sidecar is stale: the list's header, inverse search,
    forward search."""

    def __init__(self, s, sidecar_ns):
        import types
        self.s = s
        self.sidecar = os.path.join(TMP, "fake doc.synctex.gz")
        self.tex = os.path.join(TMP, "fake doc.tex")
        fake_sidecar(self.sidecar, s.v.n_pages(), ns=sidecar_ns)
        with open(self.tex, "w") as f:
            f.write("x\n")
        self.real = (V.synctex_tool, V.run_synctex)
        V.synctex_tool = lambda: types.SimpleNamespace(mode="native",
                                                       argv=["synctex"])
        out = ("SyncTeX result begin\nOutput:x\nInput:%s\nLine:12\n"
               "Column:-1\nSyncTeX result end\n" % self.tex)
        V.run_synctex = lambda spec, args, timeout=20: (out, "")
        self.attach(s.v)

    def attach(self, v):
        v.sync_usable = lambda: True
        v.has_sidecar = lambda: True
        v.sync_sidecar = self.sidecar

    def header(self):
        lst = self.s.lst()
        for _ in range(200):
            M.tick()
            pump(self.s.v, 0.02)
            if lst.sources:
                break
        return "older than the PDF" in lst._head_text()

    def inverse(self):
        v = self.s.v
        found = v._lookup_source(0, 10.0, 10.0)
        v._inverse_done(*found[1:])
        return found[4], v.view._st.get("pdfpane_sync") or ""

    def forward(self):
        v, seen = self.s.v, []
        v._forward_done = lambda *a: seen.append(a)
        v._post = lambda gen, cb, on_stale=None, late_line=True: cb()
        try:
            v._run_forward(v.doc_gen, self.tex, 1, 1, False)
        finally:
            del v._forward_done
            del v._post
        return seen[0][5] if seen else None

    def three(self):
        """(header, inverse, forward): which say the sidecar is stale."""
        return (self.header(), self.inverse()[0], self.forward())

    def close(self):
        V.synctex_tool, V.run_synctex = self.real
        for path in (self.sidecar, self.tex):
            if os.path.exists(path):
                os.remove(path)


def own_records():
    return V.own_saves()


def forget_own_saves():
    path = V._cache_file(V.OWN_SAVES_FILE)
    if os.path.exists(path):
        os.remove(path)


def reopened(s):
    """The tab closed and the PDF opened again (File > Open: a new tab and
    Viewer, no pdf_pane_built): the new Scene, on the same file."""
    s.close()
    s.window.remove(s.view)
    return Scene(window=s.window)


def restored_doc():
    """The shared fake PDF put back as built: fresh bytes at the fixture's
    build time, and no record (each B row starts from a build)."""
    path = os.path.join(TMP, "fake doc.pdf")
    if os.path.exists(path):
        os.remove(path)
    forget_own_saves()


@row("B1")
def _():
    """Review 6's reopen-after-save: a build at T1, our save at T2, the tab
    closed, the PDF opened again: built_ns = T1 from own-saves.json; no
    stale note, links not dim, inverse and forward search say no "older",
    the header/foot line reads `source links: from the build of T1`.
    Revert: the record not asked at the claim -> stale=(True, True, True),
    `from the build of T2`."""
    restored_doc()
    s = Scene()
    sync = None
    try:
        build = s.v.built_ns
        our_save(s.v, 33)
        s = reopened(s)
        sync = Sync(s, build)
        got = sync.three()
        link = label_of(s.lst(), s.v)
        check("B1 reopened after our save: the build's time, nothing stale",
              s.v.built_ns == build and got == (False, False, False)
              and built_line(build) in link,
              "built %s vs %s stale=%s %r" % (
                  s.v.built_ns, build, got,
                  link[link.find("source links"):][:50]))
    finally:
        if sync is not None:
            sync.close()
        s.close()


@row("B2")
def _():
    """A foreign save after ours: the PDF rewritten by another program (new
    bytes, a new mtime, replaced: a new inode); opened again: no record
    matches, built_ns is the claim's mtime, the stale warning stands; our
    save's record is untouched. Revert: records matched by the path -> the
    foreign save taken as ours."""
    restored_doc()
    s = Scene()
    sync = None
    try:
        build = s.v.built_ns
        our_save(s.v, 33)
        ours = own_records()
        path = s.v.path
        s.close()
        with open(path, "rb") as f:
            data = f.read()
        with open(path + ".new", "wb") as f:
            f.write(data + b"% another program's save\n")
        later = os.stat(path).st_mtime_ns + 600 * 10 ** 9
        os.utime(path + ".new", ns=(later, later))
        os.replace(path + ".new", path)
        s.window.remove(s.view)
        s = Scene(window=s.window)
        sync = Sync(s, build)
        got = sync.three()
        check("B2 a foreign save: no record matches, the mtime, stale warned",
              s.v.built_ns == later and got == (True, True, True)
              and own_records() == ours,
              "built %s want %s stale=%s" % (s.v.built_ns, later, got))
    finally:
        if sync is not None:
            sync.close()
        s.close()
        restored_doc()


@row("B3")
def _():
    """The bound, per document, end to end (OS-1): document a saved once,
    document b saved 1000 times: 2 records, and a opened again gives a's
    build; a corrupt own-saves.json loads as empty and the next save writes
    a whole one. (The 251-document bound and a second spelling are
    test_savenet's.) Revert: a record replacing only an equal `after` ->
    a's record evicted by b's saves."""
    restored_doc()
    s = Scene()
    other = None
    try:
        build_a = s.v.built_ns
        our_save(s.v, 33)
        b_view, b = fake_tab(s.window, 4, FakeBackend(), name="b doc.pdf")
        other = b
        for _ in range(1000):
            our_save(b, 1)
        records = own_records()
        s = reopened(s)
        check("B3 a once, b 1000 times: 2 records, a's reopen its build",
              len(records) == 2 and s.v.built_ns == build_a,
              "%d records, built %s vs %s" % (len(records), s.v.built_ns,
                                              build_a))
        with open(V._cache_file(V.OWN_SAVES_FILE), "w") as f:
            f.write("{not json")
        empty = own_records()
        our_save(s.v, 1)
        with open(V._cache_file(V.OWN_SAVES_FILE)) as f:
            whole = json.load(f)
        check("B3 a corrupt file loads empty; the next save writes a whole "
              "one", empty == [] and isinstance(whole, list)
              and len(whole) == 1, repr(whole)[:80])
    finally:
        if other is not None:
            done_closing(other)
            os.remove(other.path)
        s.close()
        restored_doc()


def restore_case(s, keep_open):
    """Review 6's F4: build T1, our save T2, a backup by cp -p, a rebuild
    T3 claimed, then the backup restored by cp -p (in place, the same
    inode). (built_ns after the rebuild, after the restore, T1, T3)."""
    path = s.v.path
    build = s.v.built_ns
    our_save(s.v)
    backup = os.path.join(TMP, "backup.pdf")
    shutil.copy2(path, backup)
    saved = os.stat(path)
    with open(path, "ab") as f:
        f.write(b"% rebuilt\n")
    t3 = saved.st_mtime_ns + 3600 * 10 ** 9
    os.utime(path, ns=(t3, t3))
    s.v._claim(os.stat(path))               # the rebuild, reloaded
    after_rebuild = s.v.built_ns
    if not keep_open:
        s = reopened(s)
    shutil.copy2(backup, path)              # the restore, cp -p
    os.remove(backup)
    if keep_open:
        s.v._claim(os.stat(path))           # the open tab's reload
    else:
        s.close()
        s.window.remove(s.view)
        s = Scene(window=s.window)
    return s, after_rebuild, s.v.built_ns, build, t3


@row("B4")
def _():
    """Review 6's F4, reopened: the restored file matches our save's record
    again (kept, not dropped at the rebuild): built_ns = T1, the label
    `source links: from the build of T1`. Revert: records dropped when they
    stop matching -> T2,
    the save's time."""
    restored_doc()
    s = Scene()
    try:
        s, rebuilt, restored, build, t3 = restore_case(s, keep_open=False)
        link = label_of(s.lst(), s.v)
        check("B4 restored in place, reopened: the build's time",
              rebuilt == t3 and restored == build
              and built_line(build) in link,
              "%s / %s vs T1 %s" % (rebuilt, restored, build))
    finally:
        s.close()
        restored_doc()


@row("B10")
def _():
    """B4 with the tab open (OS-3): the open tab's reload of the restored
    file asks the record: built_ns = T1, as a reopen gives, and the list's
    header/foot line says `source links: from the build of T1`. Revert:
    the record asked at a first claim only -> T2."""
    restored_doc()
    s = Scene()
    try:
        s, rebuilt, restored, build, t3 = restore_case(s, keep_open=True)
        link = label_of(s.lst(), s.v)
        check("B10 restored in place, the open tab reloaded: the build's time",
              rebuilt == t3 and restored == build
              and built_line(build) in link,
              "%s / %s vs T1 %s %r" % (rebuilt, restored, build,
                                       link[link.find("source links"):][:50]))
    finally:
        s.close()
        restored_doc()


@row("B6")
def _():
    """The record is written only by our own save's claim, with the stat
    after the save: a load, a reload of the unchanged file, a rename and a
    reload of another version write none. (The wiring half is
    test_wiring's.) Revert: a record at every claim -> a foreign rewrite
    recorded on its next reload."""
    restored_doc()
    s = Scene()
    home = os.path.join(TMP, "fake doc.pdf")
    try:
        empty = own_records()
        s.v._claim(os.stat(s.v.path))
        followed, _new = renamed(s, "renamed doc.pdf")
        new_version(s.v)
        none = own_records()
        our_save(s.v, 5)
        after = own_records()
        st = os.stat(s.v.path)
        check("B6 no record from a load, a reload, a rename, a new version; "
              "our save writes one, its stat after the save",
              empty == [] and none == [] and followed and len(after) == 1
              and V.savenet.identity_of_text(after[0]["after"])
              == V.savenet.identity(st),
              "%r %r %r" % (empty, none, after))
    finally:
        s.close()
        if not os.path.exists(home):
            os.rename(s.v.path, home)
        s.v.path = home
        restored_doc()


@row("B7")
def _():
    """The resolver finds the open tab's Viewer through find_view's
    one-document rule when the path asked differs from the tab's in a
    folder's case (names_the_pdf answering "same file", as Windows and
    macOS do); no record exists, so only the Viewer can say. Revert: an
    exact-string lookup -> no Viewer, None (the mtime)."""
    from PdfPane.core import savenet
    restored_doc()
    s = Scene()
    real = savenet.names_the_pdf
    home = os.path.join(TMP, "fake doc.pdf")
    try:
        build = s.v.built_ns
        our_save(s.v, 33)
        forget_own_saves()
        spelled = os.path.join(TMP, "Fake Doc.pdf")
        s.v.path = spelled
        s.view.settings().set("pdf_pane_path", spelled)
        savenet.names_the_pdf = lambda name, pdf, *a, **k: (
            "exact" if name == pdf else "same file"
            if name.lower() == pdf.lower() else "not")
        answer = V.build_time(home)
        check("B7 another spelling: the open Viewer's build time",
              answer == build and answer != os.stat(home).st_mtime_ns,
              "%s vs %s" % (answer, build))
    finally:
        savenet.names_the_pdf = real
        s.v.path = home
        s.view.settings().set("pdf_pane_path", home)
        s.close()
        restored_doc()


@row("B8")
def _():
    """The precedence at every claim that is not our save (OS-3): a claim
    equal to _built_claim (a matching pdf_pane_built at a restore) keeps
    its value even where a record says another; otherwise a matching record
    gives its; otherwise the claim's mtime; our save never moves it.
    Revert: the record asked before _built_claim's test -> the restored
    tab's own value overridden."""
    restored_doc()
    s = Scene()
    try:
        st = os.stat(s.v.path)
        claim = V._state_of(st)
        mine, theirs = claim[0] - 7 * 60 * 10 ** 9, claim[0] - 9 * 60 * 10 ** 9
        V.record_own_save(s.v.path, st, theirs)
        s.v.built_ns, s.v._built_claim = mine, claim   # its pdf_pane_built
        s.v._claim(os.stat(s.v.path))
        kept = s.v.built_ns
        s.v._built_claim = None
        s.v._claim(os.stat(s.v.path))
        recorded = s.v.built_ns
        forget_own_saves()
        s.v._built_claim = None
        s.v._claim(os.stat(s.v.path))
        bare = s.v.built_ns
        before = s.v.built_ns
        our_save(s.v, 3)
        check("B8 _built_claim first, then the record, then the mtime; a "
              "save moves nothing", kept == mine and recorded == theirs
              and bare == claim[0] and s.v.built_ns == before,
              "%s %s %s %s" % (kept == mine, recorded == theirs,
                               bare == claim[0], s.v.built_ns == before))
    finally:
        s.close()
        restored_doc()


@row("B9")
def _():
    """The SyncTeX status command from the .tex after our save and the
    tab's close (no Viewer of the PDF): it reads the build's time through
    build_time -- the record -- and says the sidecar is fresh (OS-2).
    Revert: the resolver skipped -> "MAYBE STALE: ... 33 minutes older
    than the PDF" (rule R's age hedge)."""
    import contextlib
    import io

    class TexTab(BufferView):
        def __init__(self, path):
            BufferView.__init__(self)
            self.path = path

        def file_name(self):
            return self.path

        def rowcol(self, point):
            return (self.text.count("\n", 0, point),
                    point - (self.text.rfind("\n", 0, point) + 1))

    restored_doc()
    s = Scene()
    sync = None
    try:
        build = s.v.built_ns
        sync = Sync(s, build)
        our_save(s.v, 33)
        s.close()
        s.window.remove(s.view)
        source = TexTab(sync.tex)
        source.settings().set("pdf_pane_pdf", s.v.path)
        s.window.add(source, select=False)
        texts = []
        command = P.PdfPaneSynctexStatusCommand(s.window)
        command._show = texts.append
        with contextlib.redirect_stdout(io.StringIO()):
            command._collect(source)
        sublime.drain()
        lines = [line.strip() for text in texts for line in text.splitlines()
                 if "STALE" in line or line.strip().startswith("fresh")]
        check("B9 the check from the .tex, the PDF closed: fresh",
              not V.VIEWERS.get(s.view.id())
              and lines == ["fresh: nothing shows it is another build's"],
              repr(lines))
    finally:
        if sync is not None:
            sync.close()
        restored_doc()


@row("B11")
def _():
    """Two writers on one own-saves.json (OS-7): another process's record
    written between two of ours is kept, since each write re-reads the file
    and upserts into it; every write goes through its own mkstemp name in
    the folder, and none is left. Revert: an in-memory copy written whole
    -> the other process's record lost."""
    import tempfile as _tempfile
    restored_doc()
    s = Scene()
    other = None
    made = []
    real = _tempfile.mkstemp
    V.tempfile.mkstemp = lambda *a, **k: made.append(k.get("dir")) or \
        real(*a, **k)
    try:
        our_save(s.v, 3)
        # The other process: its own record of another document, on disk.
        other = os.path.join(TMP, "theirs.pdf")
        with open(other, "wb") as f:
            f.write(b"%PDF-1.4 theirs\n")
        theirs = V.savenet.own_save_record(other, os.stat(other), 12345)
        on_disk = V.savenet.own_save_upsert(
            V.savenet.own_save_records(V._cache_load(V.OWN_SAVES_FILE)),
            theirs, V.OWN_SAVES_MAX)
        with open(V._cache_file(V.OWN_SAVES_FILE), "w") as f:
            json.dump(on_disk, f)
        our_save(s.v, 3)
        paths = sorted(r["path"] for r in own_records())
        folder = os.path.dirname(V._cache_file(V.OWN_SAVES_FILE))
        left = [n for n in os.listdir(folder) if n.endswith(".tmp")]
        check("B11 the other writer's record kept; a mkstemp name per write",
              paths == sorted([other, os.path.abspath(s.v.path)])
              and made == [folder, folder] and left == [],
              "%s %s %s" % (paths, made, left))
    finally:
        V.tempfile.mkstemp = real
        if other and os.path.exists(other):
            os.remove(other)
        s.close()
        restored_doc()


@row("B12")
def _():
    """The record is on disk when _claim(by_save=True) returns (nothing
    drained, no timer); a read neither writes nor reorders. Revert: a
    deferred flush -> nothing on disk at the return."""
    restored_doc()
    s = Scene()
    try:
        st = os.stat(s.v.path)
        later = st.st_mtime_ns + 60 * 10 ** 9
        os.utime(s.v.path, ns=(later, later))
        s.v._claim(os.stat(s.v.path), by_save=True, text_kept=True)
        with open(V._cache_file(V.OWN_SAVES_FILE)) as f:
            at_return = json.load(f)
        stamp = os.stat(V._cache_file(V.OWN_SAVES_FILE)).st_mtime_ns
        for _ in range(3):
            V.build_time(s.v.path)
            V.own_saves()
        check("B12 on disk at the return; reads write nothing",
              len(at_return) == 1 and os.stat(V._cache_file(
                  V.OWN_SAVES_FILE)).st_mtime_ns == stamp,
              repr(at_return)[:80])
    finally:
        s.close()
        restored_doc()


# Review 7's round: a damaged store, and the rows only its probes caught.

#: Review 7's damaged own-saves.json files (r7_store.py, r7_ui.py).
DAMAGED = {
    "truncated": '[{"after": ["1", "2", "3", "4"], "bui',
    "not json": "{not json",
    "a dict": '{"after": ["1","2","3","4"], "built": "5", "path": "x"}',
    "garbage list": '[1, "x", null, [], {}, {"after": 3}]',
    "invalid utf-8": b"[\xff\xfe\x00]",
    "NUL bytes": b"\x00" * 64,
    "built Infinity": '[{"after": ["1","2","3","4"], "built": Infinity, '
                      '"path": "/x.pdf"}]',
    "after Infinity": '[{"after": ["1","2",Infinity,"4"], "built": "5", '
                      '"path": "/x.pdf"}]',
    "built NaN": '[{"after": ["1","2","3","4"], "built": NaN, '
                 '"path": "/x.pdf"}]',
    "deep nesting": "[" * 200000 + "]" * 200000,
    "huge digits": '[{"after": ["%s","2","3","4"], "built": "5", '
                   '"path": "/x.pdf"}]' % ("9" * 5000),
    "a float built": '[{"after": ["1","2","3","4"], "built": 1e400, '
                     '"path": "/x.pdf"}]',
}


@row("R7-A")
def _():
    """Review 7, F-A: a damaged own-saves.json -- an Infinity or 1e400 where
    a number goes, 200,000 brackets deep, not UTF-8 -- loads as empty with
    one console line and raises nowhere: the PDF opens (its claim made),
    build_time answers, and our next save writes a whole file. The same for
    places.json, whose load had the same recursion hole. Revert: the
    store's load or the records' filter catching only the errors they
    expected -> every PDF's open raises."""
    import contextlib
    import io
    bad = []
    for label, body in DAMAGED.items():
        restored_doc()
        store = V._cache_file(V.OWN_SAVES_FILE)
        os.makedirs(os.path.dirname(store), exist_ok=True)
        with open(store, "wb" if isinstance(body, bytes) else "w") as f:
            f.write(body)
        out = io.StringIO()
        s = None
        try:
            with contextlib.redirect_stdout(out):
                empty = V.own_saves()
                s = Scene()
                answer = V.build_time(s.v.path)
                our_save(s.v, 2)
            with open(store) as f:
                whole = json.load(f)
            if not (empty == [] and s.v.claim is not None
                    and answer == s.v.built_ns and isinstance(whole, list)
                    and len(whole) == 1
                    and out.getvalue().count("could not be read") <= 1):
                bad.append((label, out.getvalue()[:60]))
        except BaseException as e:
            bad.append((label, repr(e)[:60]))
        finally:
            if s is not None:
                s.close()
    restored_doc()
    places = V._cache_file(V.PLACES_FILE)
    with open(places, "w") as f:
        f.write("[" * 200000 + "]" * 200000)
    V._places = None
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            loaded = V.places()
        places_ok = loaded == {} and "could not be read" in out.getvalue()
    except BaseException as e:
        places_ok = repr(e)
    finally:
        os.remove(places)
        V._places = None
    check("R7-A every damaged own-saves.json loads empty, nothing raises",
          not bad, repr(bad[:3]))
    check("R7-A a damaged places.json loads empty, one line",
          places_ok is True, repr(places_ok))


@row("R7-01")
def _():
    """Review 7's r7_carried: a carried claim of version X with no carried
    build, while the file on disk is our earlier save restored in place (a
    record matches it): X's build is X's mtime, not the record's -- the
    record is asked only when the stat describes the claim. Revert: the
    record asked for whatever stat -> X labelled with an older build."""
    from PdfPane.core import declined
    restored_doc()
    s = Scene()
    try:
        path = s.v.path
        our_save(s.v, 33)
        backup = os.path.join(TMP, "b.pdf")
        shutil.copy2(path, backup)
        with open(path, "ab") as f:
            f.write(b"% version X\n")
        tx = os.stat(path).st_mtime_ns + 7200 * 10 ** 9
        os.utime(path, ns=(tx, tx))
        claim_x = V._state_of(os.stat(path))
        shutil.copy2(backup, path)          # our save back, in place
        os.remove(backup)
        s.v.built_ns = None
        s.v._claim_carried(s.v.claim_gen, claim_x, declined.CHANGED, None)
        check("R7-01 a carried claim of X, our save on disk: X's own time",
              s.v.built_ns == claim_x[0],
              "%s vs X %s" % (s.v.built_ns, claim_x[0]))
    finally:
        s.close()
        restored_doc()


@row("R7-05")
def _():
    """Review 7's r7-05/r7-06: a record that cannot be written -- the cache
    folder unwritable, or a directory where own-saves.json goes -- says one
    console line, raises nothing, leaves no temporary file, and keeps every
    other document's record whole. Reverts: the temporary file not removed
    on a failed write; the record's failure raised into our save."""
    import contextlib
    import io
    restored_doc()
    s = Scene()
    store = V._cache_file(V.OWN_SAVES_FILE)
    folder = os.path.dirname(store)
    results = {}
    try:
        our_save(s.v, 2)
        before = open(store).read()
        other = os.path.join(TMP, "unrecorded.pdf")
        with open(other, "wb") as f:
            f.write(b"%PDF-1.4 x\n")
        for arm in ("unwritable", "a directory in the way"):
            if arm == "unwritable":
                os.chmod(folder, 0o500)
            else:
                os.remove(store)
                os.makedirs(store)
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    V.record_own_save(other, os.stat(other), 7)
                raised = None
            except BaseException as e:
                raised = repr(e)
            finally:
                os.chmod(folder, 0o700)
            left = [n for n in os.listdir(folder) if n.endswith(".tmp")]
            kept = arm != "unwritable" or open(store).read() == before
            results[arm] = (raised is None and out.getvalue().count(
                "could not record") == 1 and not left and kept,
                raised, out.getvalue().strip()[:60], left)
            if arm != "unwritable":
                shutil.rmtree(store)
        os.remove(other)
        check("R7-05 an unwritable cache, a directory in the way: one line, "
              "no raise, no temporary file, the other records kept",
              all(r[0] for r in results.values()), repr(results))
    finally:
        os.chmod(folder, 0o700)
        if os.path.isdir(store):
            shutil.rmtree(store)
        s.close()
        restored_doc()


# v3.12's rows (P4, P5, P7, P8, P11, P17, P18): the panel's status line,
# the transient helper, the reserved column, the one-call batch write.

NOT_IN_FRONT = "PdfPane: fake doc.pdf is not in front -- Enter brings it"


def put_in_front(s):
    """Another tab in front of the PDF in its group (the PDF unselected),
    the keyboard in the list."""
    other = PdfTab()
    s.window.add(other)
    s.focus(s.panel())
    return other


def told(s, since=0):
    """What the list's window was told since `since`."""
    return s.window.messages[since:]


@row("P4")
def _():
    """B3, the panel form (v3.12): a tab covers the PDF, the caret on row
    30 of a list longer than the panel, then three more refused moves:
    each posts the not-in-front line through the list's own window, the
    header and the foot carry it, and no pdfpane_find key is set (P17).
    Then each arm that brings the PDF back -- a click on its tab (or
    ctrl+Tab: the activation), Enter, the poll after the cover went --
    takes the message down once, in _front's set -> None edge; a
    successful move clears nothing. Reverts: the clear in _sight_ok ->
    the tab click leaves the message; the key set as before -> P17;
    sublime.status_message -> the list's window is told nothing."""
    for arm in ("tab click", "Enter", "poll"):
        s = Scene(needles={p: 3 for p in range(40)}, n_pages=40)
        try:
            other = put_in_front(s)
            key = s.view._st.get("pdfpane_find")
            mark = len(s.window.messages)
            for index in (30, 31, 32, 33):
                at_row(s, index)
            lst = s.lst()
            ends = head_foot(s.panel())
            check("P4 %s: every refused move tells the list's window" % arm,
                  told(s, mark) == [NOT_IN_FRONT] * 4
                  and M._TRANSIENTS[s.window.id()][0] == M.NOT_IN_FRONT,
                  repr(told(s, mark)))
            check("P4 %s: the header and the foot carry it" % arm,
                  len(ends) == 2 and all(
                      "fake doc.pdf is not in front -- Enter brings it" in end
                      for end in ends), repr(ends))
            check("P17 %s: no pdfpane_find key on the not-in-front path"
                  % arm, s.view._st.get("pdfpane_find") == key,
                  repr(s.view._st.get("pdfpane_find")))
            mark = len(s.window.messages)
            if arm == "tab click":
                s.focus(s.view)             # its activation, as ctrl+Tab
            elif arm == "Enter":
                P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
            else:
                s.window.selected[0] = {s.view.id()}    # the cover closed
                M.tick()
            sublime.drain()
            gone = told(s, mark).count("")
            check("P4 %s: the message taken down once, the note gone" % arm,
                  gone == 1 and lst.front_note is None
                  and not any("not in front" in end
                              for end in head_foot(s.panel())),
                  repr(told(s, mark)))
            s.window.remove(other)
            s.focus(s.panel())
            mark = len(s.window.messages)
            at_row(s, 35)
            at_row(s, 36)
            check("P4 %s: a successful move clears nothing" % arm,
                  told(s, mark) == [] and s.v._previewed is not None,
                  repr(told(s, mark)))
        finally:
            s.close()


@row("P11")
def _():
    """The not-in-front note in the header survives an index chunk
    delivery's re-say: it is composed by _head_text. Revert: the note
    written into the header by its own writer -> erased by the re-say."""
    s = Scene()
    try:
        put_in_front(s)
        at_row(s, 2)
        lst = s.lst()
        s.v._list_say(lst.sub, again=True)      # what each chunk's say does
        head = head_foot(s.panel())[0]
        check("P11 the header keeps the note through a re-say",
              "fake doc.pdf is not in front" in head, repr(head))
    finally:
        s.close()


@row("P18")
def _():
    """The transient helper: a post goes to the window named; a clear
    takes down only its own -- never another kind, another window, another
    owner's, or one 5 s old or more. Revert: an unconditional
    status_message("") -> another kind's line wiped."""
    one, two = FakeWindow(), FakeWindow()
    real = M._clock
    now = [1000.0]
    M._clock = lambda: now[0]
    try:
        M.post(one, "PdfPane: x", M.NOT_IN_FRONT, "panel:1")
        check("P18 a post goes to its window only",
              one.messages == ["PdfPane: x"] and two.messages == [],
              repr((one.messages, two.messages)))
        M.clear(two, M.NOT_IN_FRONT, "panel:1")
        M.clear(one, M.FIND_ALL, "panel:1")
        M.clear(one, M.NOT_IN_FRONT, "panel:2")
        check("P18 another window, kind or owner: nothing cleared",
              one.messages == ["PdfPane: x"] and two.messages == [],
              repr((one.messages, two.messages)))
        M.post(one, "PdfPane: y", M.FIND_ALL, "panel:1")
        M.clear(one, M.NOT_IN_FRONT, "panel:1")
        check("P18 a newer line of another kind stands",
              one.messages[-1] == "PdfPane: y", repr(one.messages))
        now[0] += M.TRANSIENT_S
        M.clear(one, M.FIND_ALL, "panel:1")
        check("P18 5 s old: not cleared (another message may stand)",
              one.messages[-1] == "PdfPane: y", repr(one.messages))
        M.post(one, "PdfPane: z", M.FIND_ALL, "panel:1")
        now[0] += M.TRANSIENT_S - 0.1
        M.clear(one, M.FIND_ALL, "panel:1")
        M.clear(one, M.FIND_ALL, "panel:1")
        check("P18 its own, young: cleared, once",
              one.messages[-2:] == ["PdfPane: z", ""], repr(one.messages))
    finally:
        M._clock = real
        for window in (one, two):
            if window in sublime._windows:
                sublime._windows.remove(window)


@row("P4b")
def _():
    """Finding 11: the panel's other refused moves are said through the
    list's window too -- an inert panel's reason, and a PDF that is not
    laid out (`is not ready yet`), which said nothing. Revert: the PDF not
    ready returns silently."""
    s = Scene()
    try:
        lst = s.lst()
        s.focus(s.panel())
        lst.inert = True
        mark = len(s.window.messages)
        at_row(s, 1)
        inert = told(s, mark)
        lst.inert = False
        layout, s.v.layout = s.v.layout, None
        mark = len(s.window.messages)
        at_row(s, 2)
        s.v.layout = layout
        ready = told(s, mark)
        check("P4b an inert panel's refusal, through its window",
              len(inert) == 1 and inert[0].startswith(
                  "PdfPane: the PDF changed since this list read it"),
              repr(inert))
        check("P4b the PDF not laid out: `is not ready yet`",
              ready == ["PdfPane: fake doc.pdf is not ready yet"],
              repr(ready))
    finally:
        s.close()


LISTED = 'PdfPane: Find All "needle" -- the list is in the panel below'


@row("P7")
def _():
    """B7 (v3.12), the panel form: every Find All that reaches _perform
    posts a PdfPane line through its own window -- the list's line, never
    Sublime's `Found N` left standing; the empty-field line for a
    whitespace-only field (rig Q-WS: the build left `Found 21 matches`).
    Escape, or the handoff's find panel taking the slot, within 5 s takes
    the find-all line down; a landing's note that won is not taken down;
    nor is the line after 5 s. Reverts: open() returning "" -> no list
    line; no fallback -> nothing said for the whitespace field; Escape
    clearing any kind -> the note wiped; sublime.status_message -> the
    window is told nothing."""
    s = Scene(press=False)
    real = M._clock
    try:
        mark = len(s.window.messages)
        s.find_all()
        lst = s.lst()
        check("P7 Find All: the list's line, through its own window",
              told(s, mark)[-1:] == [LISTED]
              and M._TRANSIENTS[s.window.id()][::2] == (M.FIND_ALL,
                                                       lst.token),
              repr(told(s, mark)))
        mark = len(s.window.messages)
        lst.escape()
        M.tick()
        check("P7 Escape within 5 s: the find-all line taken down",
              told(s, mark) == [""], repr(told(s, mark)))
        s.focus(s.view)
        s.find_all()
        s.window.run_command("show_panel", {"panel": "find"})
        mark = len(s.window.messages)
        M.tick()
        check("P7 the handoff's find panel takes the slot: taken down",
              told(s, mark) == [""], repr(told(s, mark)))
        s.focus(s.view)
        mark = len(s.window.messages)
        F._perform(s.window, "all", None, note="PdfPane: the landing's note")
        settle(s.v, s.finished, 20)
        s.lst().escape()
        M.tick()
        check("P7 a landing's note wins and is not taken down",
              told(s, mark) == ["PdfPane: the landing's note"],
              repr(told(s, mark)))
        s.focus(s.view)
        s.find_all()
        later = real() + M.TRANSIENT_S + 1
        M._clock = lambda: later
        mark = len(s.window.messages)
        s.lst().escape()
        M.tick()
        check("P7 after 5 s the line is not taken down",
              told(s, mark) == [], repr(told(s, mark)))
        M._clock = real
        s.focus(s.view)
        for text in ("   ", ""):
            field(s.window, text)
            mark = len(s.window.messages)
            F.act(s.window, "all")
            sublime.drain()
            check("P7 a field of %r: the empty-field line, not Found N"
                  % text, told(s, mark) == [F.FIND_ALL_FIRST],
                  repr(told(s, mark)))
    finally:
        M._clock = real
        field(s.window, "needle")
        s.close()


@row("P7p")
def _():
    """B7 on the prompt's route (Prompt.find_all; review 9, F5, the
    reviewer's W4): the list's line through the prompt's window; a
    whitespace-only prompt text: the empty-field line. Revert: the old
    `if message: sublime.status_message(message)` -> the window told
    nothing."""
    for text, want in (("needle", LISTED), ("   ", F.FIND_ALL_FIRST)):
        s = Scene(press=False, needles={p: 1 for p in range(10)}, n_pages=10)
        try:
            F._FALLBACK[s.view.id()] = "the probe's"
            F.note_active(s.view)
            bar = F.bar_for(s.window, create=True)
            bar.open(s.view, s.v, text)
            mark = len(s.window.messages)
            bar.find_all()
            sublime.drain()
            settle(s.v, lambda: s.lst() is None or s.finished(), 10)
            check("P7p prompt %r: %r" % (text, want),
                  told(s, mark)[-1:] == [want], repr(told(s, mark)))
        finally:
            F._FALLBACK.pop(s.view.id(), None)
            s.close()


@row("P4c")
def _():
    """The not-in-front line goes with the list (review 9, F3): Escape
    with the PDF still covered, and the list retired (its PDF closed),
    take it down -- no list takes Enter then. Reverts: the hidden branch
    of tick, or retire, clearing only find-all -> it stays up to 5 s."""
    for arm in ("Escape", "retired"):
        s = Scene()
        try:
            other = put_in_front(s)
            # The view in front is the covering one, which the panel's
            # hide gives the keyboard back to (the fake's default answer is
            # the group's first view, the PDF, which would uncover it).
            s.window.active_view = lambda: sublime.fresh(other)
            at_row(s, 2)
            lst = s.lst()
            mark = len(s.window.messages)
            if arm == "Escape":
                lst.escape()
                M.tick()
            else:
                lst.retire(destroy=True)
            check("P4c %s with the PDF covered: the line taken down" % arm,
                  told(s, mark) == [""], repr(told(s, mark)))
        finally:
            s.close()


@row("P5")
def _():
    """B4 (v3.12, v3.13): with a link column (a sidecar and the tool),
    every row is written with the reserved run -- 24 spaces and two --
    right after its padded label, in the row's own write, so the snippet
    starts in one column on every row (labels p. 2: and p. 12: alike) and
    the outline covers the match; with no sidecar (C14) there is no run.
    A found link is a same-length replace: the buffer's size, every row's
    snippet column, the outlines and the row map are unchanged. Reverts:
    no reserved run -> the snippet's column is the label's; a link written
    longer than the run -> the snippet shifts and the outline moves."""
    for sidecar in (True, False):
        s = Scene(press=False, needles={p: 1 for p in range(1, 12)},
                  sidecar=sidecar)
        try:
            s.find_all()
            lst = s.lst()
            panel = s.panel()

            def layout():
                lines = [line for line in rows_text(panel)[2:] if line]
                outlines = [panel.substr(region) for key in panel.regions
                            if key.startswith(M.REGION_PREFIX)
                            for region in panel.get_regions(key)]
                return lines, outlines
            lines, outlines = layout()
            column = lst.width + 2 + (len(M.RESERVED) if sidecar else 0)
            gap = " " * (column - lst.width)
            check("P5 sidecar=%s: every row's snippet at column %d" % (
                sidecar, column), len(lines) == 11 and all(
                    line[lst.width:column] == gap
                    and line[column:] == row.text and line[column] != " "
                    for line, row in zip(lines, lst.rows))
                  and len(M.RESERVED) == 26
                  and outlines == ["needle"] * 11,
                  repr(lines[:2] + outlines[:1]))
            if not sidecar:
                continue
            size = panel.size()
            starts = list(lst.starts)
            plant(lst, 0, ("source", "/a/" + "x" * 40 + ".tex", 1234, 1,
                           False))
            plant(lst, 1, ("source", "/a/b.tex", 7, 1, False))
            plant(lst, 2, ("none", "SyncTeX could not place that line"))
            after, outlines = layout()
            check("P5 a found link is a same-length replace: nothing moves",
                  panel.size() == size and lst.starts == starts
                  and outlines == ["needle"] * 11
                  and all(line[column:] == row.text
                          for line, row in zip(after, lst.rows))
                  and after[1][lst.width + 2:lst.width + 2 + M.LINK_WIDTH]
                  .rstrip() == "b.tex:7", repr(after[:3]))
        finally:
            s.close()


@row("P5w")
def _():
    """Snippets beside a link column are cut to 80 characters (8.2, 7),
    without one to 90: a row's text never pushes the snippet past where a
    row with no link column would end. Revert: 90 with a link column."""
    for sidecar, width in ((True, pdftext.SNIPPET_LINKED),
                           (False, pdftext.SNIPPET_WIDTH)):
        s = Scene(needles={1: 30, 3: 30}, sidecar=sidecar)
        try:
            texts = [row.text for row in s.lst().rows]
            longest = max(len(text.strip("…")) for text in texts)
            check("P5w sidecar=%s: snippets cut to %d" % (sidecar, width),
                  texts and longest == width, "longest %d" % longest)
        finally:
            s.close()


@row("P15")
def _():
    """Link texts are cut in the middle keeping `:line`, always exactly 24
    characters with their padding; `no source` and `not looked up` the
    same. Revert: an end cut -> the line number lost."""
    long = ("source", "/a/pgfmanual-en-library-shapes.tex", 1234, 1, False)
    text, under = M._link_text(long)
    short, n = M._link_text(("source", "C:\\x\\b.tex", 7, 1, False))
    none, zero = M._link_text(("none", "why"))
    check("P15 a long name: cut in the middle, :1234 kept, 24 wide",
          len(text) == M.LINK_WIDTH == under and "…" in text
          and text.endswith(":1234") and text.startswith("pgfmanual"),
          repr(text))
    check("P15 a short one as it is, padded; no source the same width",
          short == "b.tex:7".ljust(M.LINK_WIDTH) and n == len("b.tex:7")
          and none == M.NO_SOURCE.ljust(M.LINK_WIDTH) and zero == 0,
          repr((short, none)))


@row("P15b")
def _():
    """`no source` and `not looked up` in a run are dimmed by the syntax
    (a comment scope) -- only as a run's own text, two spaces after it,
    never a snippet that begins with those words, nor a link. Revert: the
    lookahead dropped -> such a snippet dimmed."""
    path = os.path.join(PKG, "PdfPane Matches.sublime-syntax")
    text = open(path, encoding="utf-8").read()
    pattern = re.search(r"- match: '(\^\(p.*)'\n", text).group(1)
    rule = re.compile(pattern)
    run = " " * M.LINK_WIDTH + "  "
    rows = {
        "p. 7:  " + M.NO_SOURCE.ljust(M.LINK_WIDTH) + "  the anchor": True,
        "p. 7 (old):  " + M.NOT_LOOKED_UP.ljust(M.LINK_WIDTH) + "  x": True,
        "p. 7:  " + run + "no source here and there": False,
        "p. 7:  no source here": False,
        "p. 7:  " + "b.tex:7".ljust(M.LINK_WIDTH) + "  no source": False,
    }
    got = {row: (rule.match(row) is not None
                 and rule.match(row).group(2) is not None)
           for row in rows}
    check("P15b the markers dimmed, a snippet or a link never",
          got == rows and all(rule.match(row) for row in rows),
          repr([row for row in rows if got[row] != rows[row]]))


@row("F1p")
def _():
    """Review 10, F1 (the reviewer's K2): a panel whose rows were looked up
    one answer at a time as he scrolled keeps its underlines in keys of
    LINKS_PER_KEY links, so its re-list erases them in one call a key --
    one call for up to 256 links (P14); the hidden reload before it keeps
    them (S7, his decision 2026-11-17) -- and every link opens its own
    row, live and stale. Revert: one key per answer -> a call per link."""
    real = M._isfile
    M._isfile = lambda path: path.startswith("/a/r") or real(path)
    for n in (200, 600):
        s = Scene(sidecar=True, needles={p: 10 for p in range(70)},
                  n_pages=70)
        try:
            lst = s.lst()
            panel = s.panel()
            for i in range(n):
                plant(lst, i, ("source", "/a/r%d.tex" % i, i + 1, 1, False))
            keys = len(set(lst.link_keys.values()))
            want = -(-n // M.LINKS_PER_KEY)
            bad = []
            for i in (0, n // 2, n - 1):
                del s.window.opened[:]
                double_click(panel, link_point(panel, lst, i))
                if s.window.opened != [("/a/r%d.tex:%d:1" % (i, i + 1),
                                        sublime.ENCODED_POSITION)]:
                    bad.append((i, s.window.opened))
            s.focus(s.view)
            s.window.run_command("hide_panel", {"panel": M.PANEL})
            before = getattr(panel, "link_erases", 0)
            new_version(s.v)
            s.v._lists_reclaimed()
            sublime.drain()
            kept = getattr(panel, "link_erases", 0) - before
            for i in (0, n // 2, n - 1):
                del s.window.opened[:]
                double_click(panel, link_point(panel, lst, i))
                if s.window.opened != [("/a/r%d.tex:%d:1" % (i, i + 1),
                                        sublime.ENCODED_POSITION)]:
                    bad.append(("stale", i, s.window.opened))
            stale = lst.stale
            s.window.run_command("show_panel", {"panel": M.PANEL})
            M.tick()                    # the poll re-lists it (_reset)
            erases = getattr(panel, "link_erases", 0) - before
            check("F1p %d links: %d keys; none erased at the hidden reload, "
                  "%d erase calls at the re-list; each opens its own row"
                  % (n, want, want),
                  keys == want and stale and kept == 0 and erases == want
                  and not lst.stale and not bad,
                  "keys %d kept-erases %d erases %d %r" % (
                      keys, kept, erases, bad[:2]))
        finally:
            s.close()
    M._isfile = real


@row("P9")
def _():
    """v3.13, the double-click: one whose second press lands in a found
    link's region opens its .tex exactly once (and only the by-words press
    is swapped); one elsewhere on the row -- the snippet, the label, the
    run's padding -- follows to the PDF; a single click on a link is
    Sublime's (it moves the caret, the row previews) and opens nothing.
    Reverts: no point test -> a double-click on a link follows; the first
    press swapped -> a single click opens."""
    s = Scene(sidecar=True)
    try:
        lst = s.lst()
        panel = s.panel()
        plant(lst, 2, ("source", "/a/b.tex", 7, 1, False))
        point = link_point(panel, lst, 2)
        del s.window.opened[:]
        single = listener.on_text_command(
            sublime.fresh(panel), "drag_select",
            {"event": {"x": point, "y": 0}})
        check("P9 a single click on a link is Sublime's: nothing opens",
              single is None and s.window.opened == [], repr(single))
        answer = double_click(panel, point)
        check("P9 a double-click on a link opens its source once",
              answer == ("pdf_pane_matches_open", {"index": 2})
              and s.window.opened == [("/a/b.tex:7:1",
                                       sublime.ENCODED_POSITION)],
              "%r %r" % (answer, s.window.opened))
        line = panel.line(panel.text_point(2 + 2, 0))
        elsewhere = {"the label": line.a + 1,
                     "the run's padding": lst._column(2) + 12,
                     "the snippet": line.b - 2}
        for where, at in elsewhere.items():
            del s.window.opened[:]
            s.focus(s.panel())
            at_row(s, 2)
            answer = double_click(panel, at)
            check("P9 a double-click on %s follows to the PDF" % where,
                  answer == ("pdf_pane_matches_follow", {})
                  and s.window.opened == [] and s.window.focused is s.view,
                  "%r %r" % (answer, s.window.opened))
    finally:
        s.close()


@row("P8")
def _():
    """Sched A's pin: after every list_rows and list_status call the List's
    written rows equal its subscription's count, and `done` is never said
    with rows unwritten (600 matches in batches). Revert: a deferred write
    of part of a handed batch -> done over rows not written."""
    seen = []
    real_rows, real_status = M.List.list_rows, M.List.list_status

    def after(self, what):
        if self.drawn and self.sub is not None and not self.retired:
            written = len([line for line in rows_text(self.panel)[2:]
                           if line])
            seen.append((what, written, self.sub.count,
                         self.status.state if self.status else None))

    def rows(self, batch):
        real_rows(self, batch)
        after(self, "rows")

    def status(self, said):
        real_status(self, said)
        after(self, "status")
    M.List.list_rows, M.List.list_status = rows, status
    s = None
    try:
        s = Scene(needles={p: 10 for p in range(60)}, n_pages=60)
        bad = [entry for entry in seen if entry[1] != entry[2]]
        done = [entry for entry in seen if entry[3] == listing.DONE]
        check("P8 written rows equal the subscription's count after each call",
              seen and not bad and done and done[-1][1] == 600,
              "%d calls, %d off, e.g. %r" % (len(seen), len(bad), bad[:2]))
    finally:
        M.List.list_rows, M.List.list_status = real_rows, real_status
        if s is not None:
            s.close()


# v3.15's rows (X1, X2, X5, Y1-Y15): a lookup is answered only by a clean
# run. Fake synctex tools are small Python scripts (the attack's
# classify_probe.py cases).

SYNC_BANNER = "This is SyncTeX command line utility, version 1.5\n"
SYNC_TEX = os.path.join(TMP, "y chap.tex")
open(SYNC_TEX, "w").close()


def sync_record(path=SYNC_TEX):
    return ("SyncTeX result begin\nOutput:x.pdf\nInput:%s\nLine:12\n"
            "Column:-1\nOffset:0\nContext:\nSyncTeX result end\n" % path)


def fake_synctex(name, out="", err="", rc=0, kill=False, sleep=0.0,
                 utf16=False, err_utf16=""):
    """A fake synctex: prints `out` (UTF-16 as wsl.exe does, with
    `utf16`) and `err` (and `err_utf16`, in UTF-16), then sleeps, is
    killed, or exits with `rc`."""
    path = os.path.join(TMP, "fake synctex %s.py" % name)
    data = out.encode("utf-16-le") if utf16 else out.encode()
    body = ["import os, sys, time, signal",
            "sys.stdout.buffer.write(%r); sys.stdout.flush()" % data,
            "sys.stderr.write(%r); sys.stderr.flush()" % err,
            "sys.stderr.buffer.write(%r); sys.stderr.flush()"
            % err_utf16.encode("utf-16-le")]
    if sleep:
        body.append("time.sleep(%r)" % sleep)
    if kill:
        body.append("os.kill(os.getpid(), signal.SIGKILL)")
    body.append("sys.exit(%d)" % rc)
    with open(path, "w") as f:
        f.write("\n".join(body) + "\n")
    return R.ToolSpec("synctex", [sys.executable, path], "native",
                      "synctex 1.5")


#: Y1's cases: (name, the fake's arguments, the timeout, the reason or None).
SYNC_CASES = [
    ("rc 1 after its output", dict(out=SYNC_BANNER, rc=1), 20,
     "exited with code 1"),
    ("wsl.exe's UTF-16 on stdout", dict(
        out="The Windows Subsystem for Linux instance has terminated.\r\n",
        rc=1, utf16=True), 20,
     "The Windows Subsystem for Linux instance has terminated."),
    ("rc 0, nothing on stdout", dict(), 20, "printed nothing"),
    ("killed after its banner", dict(out=SYNC_BANNER, kill=True), 20,
     "exited with code -9"),
    ("the timeout", dict(out=SYNC_BANNER, sleep=4.0), 1, "timed out"),
    ("a SyncTeX ERROR line", dict(out=SYNC_BANNER, rc=255,
                                  err="SyncTeX ERROR: bad\nusage\n"), 20,
     "SyncTeX reported an error"),
    ("rc 0, the banner only (a no-answer)", dict(out=SYNC_BANNER), 20, None),
    ("rc 0, a record", dict(out=SYNC_BANNER + sync_record()), 20, None),
    ("rc 0, a record and a warning", dict(
        out=SYNC_BANNER + sync_record(), err="SyncTeX Warning: x\n"), 20,
     None),
    # A wsl.exe warning in UTF-16 on STDERR beside a clean run: answered;
    # only stdout is read for wsl.exe's diagnostic (8.2; review 11, F3).
    ("a UTF-16 line on stderr beside a clean run", dict(
        out=SYNC_BANNER + sync_record(),
        err_utf16="wsl: Detected localhost proxy configuration but not "
                  "mirrored into WSL.\r\n"), 20, None),
]


@row("Y1")
def _():
    """run_synctex's rule (v3.15, L1): answered only for rc 0, no SyncTeX
    ERROR line, something on stdout, not wsl.exe's UTF-16; everything else
    failed with its short reason -- the launch error too. Revert: the old
    rule -> four failures answered as no-answer."""
    got = {}
    for name, how, timeout, want in SYNC_CASES:
        spec = fake_synctex(name, **how)
        got[name] = V.run_synctex(spec, ["edit", "-o", "x"], timeout)[1]
    missing = R.ToolSpec("synctex", [os.path.join(TMP, "no such synctex")],
                         "native", "synctex 1.5")
    got["could not be started"] = V.run_synctex(missing, ["edit"])[1]
    want = {name: reason for name, _h, _t, reason in SYNC_CASES}
    want["could not be started"] = "could not be started"
    bad = {name: (got[name], want[name]) for name in want
           if got[name] != want[name]
           or (want[name] is not None
               and not isinstance(got[name], V.SyncProblem))}
    check("Y1 each run answered or failed with its reason", not bad,
          repr(bad))


def sync_viewer(window, name):
    """A PDF with a sidecar beside it (a file of that name), for the rows
    that run _lookup_source and forward search for real."""
    view, v = fake_tab(window, 4, FakeBackend(), name=name)
    sidecar = os.path.splitext(v.path)[0] + ".synctex.gz"
    open(sidecar, "wb").close()
    v.sync_sidecar = sidecar
    return view, v, sidecar


@row("X1")
def _():
    """What a lookup says (v3.14, v3.15): an answered run with no record ->
    `no source`; a record whose .tex is missing -> `no source`; every
    failed run (Y1's cases), a plumbing exception and a failed probe ->
    `lookup failed`; the tool absent -> no answer (blank, the pause); a
    record -> the link. Revert: today's mapping -> `no source` for a
    failed run."""
    window = FakeWindow()
    view, v, sidecar = sync_viewer(window, "x1 doc.pdf")
    real = V.synctex_tool
    try:
        got = {}
        for name, how, timeout, _want in SYNC_CASES:
            spec = fake_synctex(name, **how)
            V.synctex_tool = lambda spec=spec: spec
            real_run = V.run_synctex
            V.run_synctex = lambda spec, args, timeout=20, _t=timeout: \
                real_run(spec, args, _t)
            try:
                got[name] = V._lookup_answer(v._lookup_source(0, 1.0, 1.0))
            finally:
                V.run_synctex = real_run
        spec = fake_synctex("off", out=SYNC_BANNER + sync_record(
            "/nowhere/x.tex"))
        V.synctex_tool = lambda: spec
        got["a .tex not here"] = V._lookup_answer(
            v._lookup_source(0, 1.0, 1.0))
        got["an exception"] = V._lookup_answer(
            ("raised", R.RendererError("C:\\x is a UNC path")))
        V.forget_synctex()
        got["the probe absent"] = V._lookup_answer(("tool",))
        kinds = {name: answer[0] for name, answer in got.items()}
        want = {name: ("failed" if reason else "none")
                for name, _h, _t, reason in SYNC_CASES}
        for name in ("rc 0, a record", "rc 0, a record and a warning",
                     "a UTF-16 line on stderr beside a clean run"):
            want[name] = "source"
        want["a .tex not here"] = "none"
        want["an exception"] = "failed"
        want["the probe absent"] = "failed"     # unknown: not "absent"
        check("X1 each outcome's kind", kinds == want,
              repr({k: (kinds[k], want[k]) for k in want
                    if kinds[k] != want[k]}))
        check("X1 the exception's reason is short and path-free",
              got["an exception"][1]
              == "a path could not be converted for WSL", repr(got))
        V._synctex_probed, V._synctex_spec = True, None     # absent, cached
        check("X1 the tool absent: no answer",
              V._lookup_answer(("tool",)) == ("absent",), "")
    finally:
        V.synctex_tool = real
        V.forget_synctex()
        done_closing(v)
        os.remove(sidecar)
    s = Scene(sidecar=True, needles={p: 1 for p in range(4)}, n_pages=4)
    try:
        lst = s.lst()
        panel = s.panel()
        panel.height = 30                    # every row on screen
        M.tick()
        answers = [("source", "/a/b.tex", 7, 1, False), ("none", "why"),
                   ("failed", "timed out", "", None), ("absent",)]
        for answer in answers:
            settle(s.v, lambda: s.look.pending, 2)
            if answer == ("absent",):
                # The worker's probe found none: the cache says so too.
                V._synctex_probed, V._synctex_spec = True, None
            s.look.pending.pop(0)(answer)
            M.tick()
        runs = [(run_of(panel, lst, i) or "").rstrip() for i in range(4)]
        check("X1 the rows: the link, no source, lookup failed, blank",
              runs == ["b.tex:7", M.NO_SOURCE, M.LOOKUP_FAILED, ""]
              and lst.pause == ("tool", None), repr((runs, lst.pause)))
    finally:
        V.forget_synctex()
        s.close()


def failing(s, reason="timed out"):
    """Answer every pending lookup of the scene as failed."""
    while s.look.pending:
        s.look.pending.pop(0)(("failed", reason, "", None))


@row("X2")
def _():
    """The bound (v3.14, v3.15): with a dead tool the lookups stop at 3 per
    list (3 failures in a row pause it), the line says why and how to retry;
    a failed row is tried at most twice, never within 10 s; Find All again
    asks the failed rows again. Revert: no pause -> unbounded retries."""
    real = M._clock
    now = [1000.0]
    M._clock = lambda: now[0]
    s = Scene(sidecar=True, needles={p: 1 for p in range(40)}, n_pages=40)
    try:
        lst = s.lst()
        for _ in range(30):
            M.tick()
            failing(s)
            now[0] += 11.0
        asked = len(s.look.asked)
        head = lst._head_text()
        check("X2 a dead tool: 3 lookups, then the list pauses",
              asked == 3 and lst.pause == ("failures", "timed out")
              and "lookups failed (timed out) -- Find All again to retry"
              in head, "asked %d %r" % (asked, head))
        s.focus(s.view)
        s.find_all()
        for _ in range(5):
            M.tick()
            failing(s)
            now[0] += 11.0
        check("X2 Find All again asks again, bounded again",
              len(s.look.asked) == asked + 3, "%d" % len(s.look.asked))
        lst._retry_all()
        lst.sources[0] = ("failed", "x")
        lst.attempts[0], lst.failed_at[0] = 1, now[0]
        check("X2 a failed row: not within 10 s, then once more, not after "
              "two", not lst._wants(0, now[0] + 9.9)
              and lst._wants(0, now[0] + 10.0)
              and (lst.attempts.__setitem__(0, 2) or True)
              and not lst._wants(0, now[0] + 100.0), "")
    finally:
        M._clock = real
        s.close()


@row("Y12")
def _():
    """The gap and the cap (L11, L12): a row's second attempt comes no
    sooner than 10 s after its first failure, on screen; with failures
    alternating with successes the list pauses at 10 failures in all.
    Reverts: no gap -> back to back; no total cap -> no pause."""
    real = M._clock
    now = [1000.0]
    M._clock = lambda: now[0]
    s = Scene(sidecar=True, needles={1: 1}, n_pages=4)
    try:
        lst = s.lst()
        M.tick()
        first = s.look.asked[-1]
        failing(s)
        M.tick()
        now[0] += 5.0
        M.tick()
        pending_before = list(s.look.asked)
        now[0] += 5.0
        M.tick()
        again = s.look.asked.count(first)
        check("Y12 the failed row's retry waits 10 s",
              again == 2 and pending_before.count(first) == 1,
              "asked %r" % s.look.asked)
    finally:
        M._clock = real
        s.close()
    s = Scene(sidecar=True, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        lst = s.lst()
        lst.panel.height = 60                # every row on screen
        good = True
        for _ in range(40):
            M.tick()
            if not s.look.pending:
                break
            answer = ("failed", "timed out", "", None) if good is False \
                else ("source", "/a/b.tex", 1, 1, False)
            good = not good
            s.look.pending.pop(0)(answer)
        check("Y12 failures between successes: paused at 10 in all",
              lst.pause == ("failures", "timed out") and lst.fail_total == 10
              and lst.fail_run == 1, "%r total %d" % (lst.pause,
                                                     lst.fail_total))
    finally:
        s.close()


@row("Y7")
def _():
    """The column and the note (L7): a PDF with a sidecar whose load probe
    found no tool (sync_absent) gets the reserved column and the tool's
    pause part; sync_usable() False does not take them away. Revert: the
    column keyed on sync_usable() -> neither."""
    s = Scene(press=False)
    try:
        s.v.sync_sidecar = os.path.join(TMP, "fake doc.synctex.gz")
        s.v.sync_absent = True
        s.find_all()
        M.tick()
        head = s.lst()._head_text()
        check("Y7 a sidecar, the tool absent: the column and the note",
              not s.v.sync_usable() and s.lst().reserved
              and M.RESERVED in s.panel().text
              and M.PAUSED["tool"] in head, head)
    finally:
        s.close()


@row("Y8")
def _():
    """Cause-true pause parts (L2): the tool absent -> what helps, no
    "Find All again", and a changed synctex_path (the cache dropped) lets
    the lookups resume at the next tick; the sidecar gone -> rebuild, then
    Find All again, which looks again; failures -> Find All again to
    retry, which asks the failed rows. Revert: one line for every cause."""
    s = Scene(sidecar=True, needles={p: 1 for p in range(8)}, n_pages=8)
    try:
        lst = s.lst()
        V._synctex_probed, V._synctex_spec = True, None     # absent, cached
        M.tick()
        head = lst._head_text()
        tool = (lst.pause == ("tool", None) and M.PAUSED["tool"] in head
                and "Find All again" not in head)
        asked = len(s.look.asked)
        V.forget_synctex()                       # synctex_path changed
        M.tick()
        resumed = lst.pause is None and len(s.look.asked) > asked
        check("Y8 the tool absent: what helps; a changed path resumes",
              tool and resumed, "%r" % head)
        s.look.pending.pop(0)(("failed", "the SyncTeX data is gone", "",
                               "data"))
        head = lst._head_text()
        asked = len(s.look.asked)
        s.focus(s.view)
        s.find_all()
        M.tick()
        check("Y8 the sidecar gone: rebuild, then Find All again, which "
              "looks again", M.PAUSED["data"] in head
              and len(s.look.asked) > asked, head)
        failing(s)
        for _ in range(4):
            M.tick()
            failing(s)
        head = lst._head_text()
        asked = len(s.look.asked)
        s.focus(s.view)
        s.find_all()
        M.tick()
        check("Y8 failures: Find All again to retry, which asks them",
              "Find All again to retry" in head and len(s.look.asked) > asked,
              head)
    finally:
        V.forget_synctex()
        s.close()


@row("Y8b")
def _():
    """The tool's absence from the load's probe counts within its probe
    generation only (the coordinator's call on Y8): a changed synctex_path
    (forget_synctex) takes the note away and the lookups resume at the next
    tick, and inverse search probes again. Revert: the generation ignored
    -> the note stays and nothing is asked."""
    s = Scene(sidecar=True, needles={p: 1 for p in range(8)}, n_pages=8)
    real_find = V.find_tool
    try:
        lst = s.lst()
        s.v.sync_sidecar = os.path.join(TMP, "fake doc.synctex.gz")
        s.v._sync_ready("absent", V.synctex_generation())
        M.tick()
        noted = lst.pause == ("tool", None) and s.v.tool_absent()
        asked = len(s.look.asked)
        V.forget_synctex()                       # synctex_path changed
        M.tick()
        check("Y8b the load's absence, then a changed path: the note goes, "
              "lookups resume", noted and lst.pause is None
              and len(s.look.asked) > asked and not s.v.tool_absent(),
              repr((noted, lst.pause, asked, len(s.look.asked),
                    s.v.tool_absent())))
        probed = []
        V.find_tool = lambda name, override=None, probe_login_shell=True, \
            report=None, **kw: probed.append(name)
        V.synctex_tool = REAL_TOOL
        del s.v.sync_usable                 # the Viewer's own, not Lookups'
        usable = s.v.sync_usable()
        s.v._lookup_source(0, 1.0, 1.0)
        check("Y8b inverse search: usable again, and it probes again",
              usable and probed == ["synctex"], repr((usable, probed)))
    finally:
        V.find_tool = real_find
        V.forget_synctex()
        s.close()


@row("X3")
def _():
    """A `no source` row in the panel is never asked again: not when it
    comes back on screen, not after 10 s. (The tab's passes read the same
    _wants; no row drives an unfrozen tab here.) Revert: retrying it -> a
    lookup at every visit."""
    real = M._clock
    now = [1000.0]
    M._clock = lambda: now[0]
    s = Scene(sidecar=True, needles={1: 1}, n_pages=4)
    try:
        lst = s.lst()
        panel = s.panel()
        M.tick()
        s.look.pending.pop(0)(("none", "SyncTeX could not place that line"))
        for top in (5, 0, 5, 0):
            panel.top = top
            now[0] += 11.0
            M.tick()
        check("X3 the panel: asked once", len(s.look.asked) == 1,
              repr(s.look.asked))
    finally:
        M._clock = real
        s.close()


@row("X6")
def _():
    """The console: one line per failure reason per list, and one at the
    pause -- ten failed rows with one reason give one line. Revert: a line
    per row."""
    import io
    import contextlib
    s = Scene(sidecar=True, needles={p: 1 for p in range(12)}, n_pages=12)
    try:
        lst = s.lst()
        lst.panel.height = 30
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for index in range(10):
                lst._failed(index, ("failed", "timed out", "detail", None))
        lines = [l for l in out.getvalue().splitlines() if l]
        check("X6 one line for the reason, one at the pause",
              sum("SyncTeX lookup failed -- timed out" in l
                  for l in lines) == 1
              and sum("source links paused" in l for l in lines) == 1,
              repr(lines))
    finally:
        s.close()


@row("Y9")
def _():
    """Find All again's reset (L4): failed answers dropped, counts reset,
    the pause cleared; found and `no source` rows untouched, and asked no
    more; the failed rows' text stays until answered again. Revert: again()
    keeping the failed answers -> never asked again."""
    s = Scene(sidecar=True, needles={p: 1 for p in range(8)}, n_pages=8)
    try:
        lst = s.lst()
        panel = s.panel()
        panel.height = 30                    # every row on screen
        M.tick()
        s.look.pending.pop(0)(("source", "/a/b.tex", 1, 1, False))
        M.tick()
        s.look.pending.pop(0)(("none", "why"))
        for _ in range(4):
            M.tick()
            failing(s)
        paused = lst.pause
        s.focus(s.view)
        s.find_all()
        check("Y9 Find All again: failed dropped, counts reset, pause gone",
              paused is not None and lst.pause is None
              and all(a[0] != "failed" for a in lst.sources.values())
              and lst.attempts == {} and lst.fail_total == 0
              and lst.sources[0][0] == "source" and lst.sources[1][0] == "none"
              and run_of(panel, lst, 2).rstrip() == M.LOOKUP_FAILED,
              repr((paused, lst.sources)))
        M.tick()
        asked = [page for page, _o in s.look.asked[-1:]]
        check("Y9 the failed rows are asked, the answered ones not",
              asked and asked[0] not in (lst.rows[0].page, lst.rows[1].page),
              repr(s.look.asked))
    finally:
        s.close()


@row("Y10")
def _():
    """_reset's reset (L6): a panel paused before a reload is re-listed
    with counts and pause cleared, and looks up its new rows. Revert: the
    pause kept across _reset."""
    s = Scene(sidecar=True, needles={p: 1 for p in range(8)}, n_pages=8)
    try:
        lst = s.lst()
        for _ in range(4):
            M.tick()
            failing(s)
        paused = lst.pause
        s.window.panel = M.PANEL
        new_version(s.v)
        s.v._lists_reclaimed()
        settle(s.v, s.finished, 20)
        asked = len(s.look.asked)
        M.tick()
        check("Y10 re-listed: no pause, no counts, its rows looked up",
              paused is not None and lst.pause is None and lst.fail_total == 0
              and len(s.look.asked) > asked, repr(lst.pause))
    finally:
        s.close()


@row("Y14")
def _():
    """The dim rule (L15): `lookup failed` in a run is dimmed like `no
    source`. Revert: the old regex."""
    path = os.path.join(PKG, "PdfPane Matches.sublime-syntax")
    text = open(path, encoding="utf-8").read()
    rule = re.compile(re.search(r"- match: '(\^\(p.*)'\n", text).group(1))
    row_ = "p. 7:  " + M.LOOKUP_FAILED.ljust(M.LINK_WIDTH) + "  the anchor"
    found = rule.match(row_)
    check("Y14 lookup failed dimmed", found is not None
          and found.group(2) == M.LOOKUP_FAILED, row_)


@row("Y2")
def _():
    """Inverse search after the change: a failed run says `PdfPane:
    SyncTeX failed (<reason>)`; an answered run with no record says it
    could not place that line; a record off this machine says so; a record
    opens its line. Revert: `could not place that line` for a failed
    run."""
    window = FakeWindow()
    view, v, sidecar = sync_viewer(window, "y2 doc.pdf")
    real = V.synctex_tool
    cases = [
        ("failed", dict(out=SYNC_BANNER, rc=1),
         "PdfPane: SyncTeX failed (exited with code 1)"),
        ("no record", dict(out=SYNC_BANNER),
         "PdfPane: SyncTeX could not place that line in the source"),
        ("off this machine", dict(out=SYNC_BANNER + sync_record(
            "/nowhere/x.tex")), "is not on this machine"),
    ]
    try:
        bad = []
        for name, how, want in cases:
            spec = fake_synctex("y2 " + name, **how)
            V.synctex_tool = lambda spec=spec: spec
            v._run_inverse(v.doc_gen, 0, 1.0, 1.0)
            sublime.drain()
            said = view._st.get("pdfpane_sync") or ""
            if want not in said:
                bad.append((name, said))
        spec = fake_synctex("y2 record", out=SYNC_BANNER + sync_record())
        V.synctex_tool = lambda: spec
        del window.opened[:]
        v._run_inverse(v.doc_gen, 0, 1.0, 1.0)
        sublime.drain()
        check("Y2 inverse search: each outcome's line, a record opens",
              not bad and window.opened
              and window.opened[-1][0].startswith(SYNC_TEX),
              repr((bad, window.opened)))
    finally:
        V.synctex_tool = real
        done_closing(v)
        os.remove(sidecar)


@row("Y3")
def _():
    """Forward search after the change: a failed run says `PdfPane:
    SyncTeX failed (<reason>)`; a run with no record and a `No tag for`
    say what they said; the status command prints `FAILED: <reason>` for a
    failed run. Revert: a failed run with output parsed as an answer."""
    window = FakeWindow()
    view, v, sidecar = sync_viewer(window, "y3 doc.pdf")
    real = V.synctex_tool
    cases = [
        ("failed", dict(out=SYNC_BANNER, rc=1),
         "PdfPane: SyncTeX failed (exited with code 1)"),
        ("no record", dict(out=SYNC_BANNER), "SyncTeX has nothing for"),
        ("no tag", dict(out=SYNC_BANNER + "SyncTeX Warning: No tag for "
                        "x.tex\n"), "is not part of"),
    ]
    try:
        bad = []
        for name, how, want in cases:
            spec = fake_synctex("y3 " + name, **how)
            V.synctex_tool = lambda spec=spec: spec
            v._run_forward(v.doc_gen, SYNC_TEX, 3, 1, False)
            sublime.drain()
            said = view._st.get("pdfpane_sync") or ""
            if want not in said:
                bad.append((name, said))
        check("Y3 forward search: each outcome's line", not bad, repr(bad))
        spec = fake_synctex("y3 status", out=SYNC_BANNER, rc=1)
        V.synctex_probe = lambda: ("present", spec, None)
        tex = PdfTab()
        tex.file_name = lambda: SYNC_TEX
        tex.is_scratch = lambda: False
        tex.rowcol = lambda point: (2, 0)
        real_for = V.for_view
        V.for_view = lambda _view: v
        import io
        import contextlib
        out = io.StringIO()
        try:
            command = P.PdfPaneSynctexStatusCommand(window)
            command._show = lambda text: None      # its tab: not modelled
            with contextlib.redirect_stdout(out):
                command._collect(tex)
                sublime.drain()
        finally:
            V.for_view = real_for
        text = out.getvalue()
        check("Y3 the status command: FAILED: <reason>, not the output",
              "FAILED: exited with code 1" in text
              and "| This is SyncTeX" not in text, text[-400:])
    finally:
        V.synctex_probe = REAL_PROBE
        V.synctex_tool = real
        done_closing(v)
        os.remove(sidecar)


REAL_PROBE = V.synctex_probe
REAL_FIND_TOOL = V.find_tool
REAL_DISTRO = R.wsl_distro


@row("Y4")
def _():
    """The probe, three-way (L3): a `-v` that outlives its timeout is a
    failure, reported; a failed probe is not cached and the next caller
    probes again; no candidate is absent, cached; a settings change drops
    the cache. Revert: a failed probe cached as absent."""
    slow = os.path.join(TMP, "slow synctex")
    with open(slow, "w") as f:
        f.write("#!/bin/sh\nsleep 3\necho 'This is SyncTeX command line "
                "utility, version 1.5'\n")
    os.chmod(slow, 0o755)
    report = []
    got = R._version_of("synctex", [slow], timeout=1, report=report)
    check("Y4 a `-v` past its timeout: no version, reported",
          got is None and report == ["timed out"], repr(report))
    calls = []

    def failing_probe(name, override=None, probe_login_shell=True,
                      report=None, **kw):
        calls.append(name)
        if report is not None:
            report.append("timed out")
        return None
    try:
        V.find_tool = failing_probe
        V.forget_synctex()
        first = V.synctex_probe()
        known = V.synctex_known()[0]
        V.synctex_probe()
        check("Y4 failed: not cached, probed again",
              first == ("failed", None, "timed out") and known == "unknown"
              and len(calls) == 2, repr((first, known, calls)))
        V.find_tool = lambda name, override=None, probe_login_shell=True, \
            report=None, **kw: calls.append(name)
        V.forget_synctex()
        absent = V.synctex_probe()
        n = len(calls)
        V.synctex_probe()
        check("Y4 absent: cached", absent == ("absent", None, None)
              and len(calls) == n and V.synctex_known()[0] == "absent",
              repr(absent))
        V.forget_synctex()
        check("Y4 a settings change drops it",
              V.synctex_known()[0] == "unknown", "")
    finally:
        V.find_tool = REAL_FIND_TOOL
        V.forget_synctex()


@row("Y5")
def _():
    """One probe at a time (L9): two concurrent callers -> one probe, and
    both have its result. Revert: no guard -> two probes."""
    calls = []
    spec = R.ToolSpec("synctex", ["synctex"], "native", "synctex 1.5")

    def slow(name, override=None, probe_login_shell=True, report=None, **kw):
        calls.append(threading.current_thread().name)
        time.sleep(0.4)
        return spec
    results = []
    try:
        V.find_tool = slow
        V.forget_synctex()
        threads = [threading.Thread(
            target=lambda: results.append(V.synctex_probe()), name=name)
            for name in ("load", "lookup")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        check("Y5 one probe for two callers, both answered",
              len(calls) == 1 and len(results) == 2
              and all(r == ("present", spec, None) for r in results),
              repr((calls, results)))
    finally:
        V.find_tool = REAL_FIND_TOOL
        V.forget_synctex()


@row("Y15")
def _():
    """The distro (L10, F15 C4): a failed ask of renderer's one cache is
    not kept; the next lookup asks again, and a .tex inside WSL then
    converts. Revert: "" cached -> every WSL .tex fails for the session."""
    spec = R.ToolSpec("synctex", ["wsl.exe", "-e", "synctex"], "wsl",
                      "synctex 1.5")
    asked = []

    def distro(report=None):
        asked.append(1)
        if len(asked) == 1:
            if report is not None:
                report.append(R.Reason(R.NOT_NAMED))
            return ""
        return "NoSuchDistro-F15"
    try:
        V.find_tool = lambda name, override=None, probe_login_shell=True, \
            report=None, **kw: spec
        R.wsl_distro = distro
        R.forget_default()
        V.forget_synctex()
        V.synctex_probe()
        try:
            V.from_tool(spec, "/home/x/a.tex")
            first = "converted"
        except R.RendererError:
            first = "raised"
        V.synctex_probe()
        second = V.from_tool(spec, "/home/x/a.tex")
        check("Y15 a failed distro asked again, then the path converts",
              first == "raised" and len(asked) == 2
              and second
              == "\\\\wsl.localhost\\NoSuchDistro-F15\\home\\x\\a.tex",
              repr((first, asked, second)))
    finally:
        V.find_tool = REAL_FIND_TOOL
        R.wsl_distro = REAL_DISTRO
        R.forget_default()
        V.forget_synctex()


F15_ASK = ["wsl.exe", "-e", "printenv", "WSL_DISTRO_NAME"]


@contextlib.contextmanager
def f15_windows(answer):
    """sys.platform win32 and run_raw answering printenv's argv with the
    name `answer[0]` (a list, changeable inside) -- a name no machine has
    -- every other argv as a program that is not there; the default's
    cache reset before and after. Yields the asks made."""
    asks = []

    def run_raw(argv, timeout=120):
        if list(argv) == F15_ASK:
            asks.append(answer[0])
            return 0, answer[0].encode() + b"\n", b"", None
        return None, b"", b"", "could not be started: FileNotFoundError: x"
    real = sys.platform, R.run_raw
    sys.platform, R.run_raw = "win32", run_raw
    R.forget_default()
    try:
        yield asks
    finally:
        sys.platform, R.run_raw = real
        R.forget_default()


F15_SYNCTEX_S1 = (
    "%s is inside WSL's Debian, and PdfPane runs synctex in your default WSL "
    "distribution, Ubuntu-F15: open the PDF and its .tex files from a mount "
    "of Debian inside Ubuntu-F15 (a \\\\wsl.localhost\\Ubuntu-F15\\... path)")
#: Its bar form (his "shorter line", 2026-11-24).
F15_SYNCTEX_BRIEF = ("%s is inside WSL's Debian, PdfPane runs synctex in "
                     "Ubuntu-F15 -- see the console")
F15_SYNCTEX = R.ToolSpec("synctex", ["wsl.exe", "-e", "synctex"], "wsl",
                         "synctex 1.5")


def f15_refusal(leaf):
    """The synctex S1 for a Debian `leaf`, as to_tool raises it."""
    with f15_windows(["Ubuntu-F15"]):
        try:
            V.to_tool(F15_SYNCTEX,
                      "\\\\wsl.localhost\\Debian\\home\\u\\" + leaf)
        except Exception as e:
            return e
    raise AssertionError("not refused")


@row("M9")
def _():
    """F15 M9, synctex on renderer's one cache: to_tool of a Debian PDF
    and of a Debian .tex, D = Ubuntu-F15, raises the synctex S1 naming
    the refused leaf; Ubuntu-F15 paths convert as today; from_tool builds
    \\\\wsl.localhost\\<the cache's D>\\... -- the D to_tool checked
    against, even when WSL would now answer another -- with no ask of its
    own; a native synctex is untouched. (A failed ask not kept: Y15, on
    the same cache.) Reverts: to_tool back to win_to_wsl; from_tool on
    its own D."""
    spec = R.ToolSpec("synctex", ["wsl.exe", "-e", "synctex"], "wsl",
                      "synctex 1.5")
    native = R.ToolSpec("synctex", ["synctex"], "native", "synctex 1.5")
    answer = ["Ubuntu-F15"]
    refused = {}
    with f15_windows(answer) as asks:
        for leaf in ("a.pdf", "a.tex"):
            try:
                V.to_tool(spec, "\\\\wsl.localhost\\Debian\\home\\u\\" + leaf)
                refused[leaf] = None
            except Exception as e:
                refused[leaf] = (str(e), getattr(e, "distro_cause", None),
                                 getattr(e, "brief", None))
        ours = (V.to_tool(spec, "\\\\wsl.localhost\\Ubuntu-F15\\home\\u\\"
                          "a.pdf"),
                V.to_tool(spec, "\\\\wsl$\\ubuntu-f15\\home\\u\\a.tex"))
        asked = len(asks)
        answer[0] = "Other-F15"              # WSL would answer another now
        back = V.from_tool(spec, "/home/u/ch 1.tex")
        drive = V.from_tool(spec, "/mnt/c/x/a.tex")
        after = len(asks)
        untouched = V.to_tool(native, "\\\\wsl.localhost\\Debian\\a.pdf")
    check("M9 a Debian PDF and .tex: the synctex S1, naming the leaf",
          refused == {leaf: (F15_SYNCTEX_S1 % leaf, "distro",
                             F15_SYNCTEX_BRIEF % leaf)
                      for leaf in ("a.pdf", "a.tex")}, repr(refused))
    check("M9 the default's paths convert as today",
          ours == ("/home/u/a.pdf", "/home/u/a.tex"), repr(ours))
    check("M9 from_tool: the cache's D, no ask of its own",
          back == "\\\\wsl.localhost\\Ubuntu-F15\\home\\u\\ch 1.tex"
          and drive == "C:\\x\\a.tex" and after == asked,
          repr((back, drive, asks)))
    check("M9 a native synctex: untouched",
          untouched == "\\\\wsl.localhost\\Debian\\a.pdf", untouched)


@row("M10")
def _():
    """F15 M10, Find All: a lookup raising S1 is "lookup failed", and the
    list pauses at once (one failure, under FAIL_RUN) with S1's bar form
    as its line (his "shorter line", 2026-11-24), no "retry"; the console
    says S1 whole once in each of its two lines. Reverts: _lookup_answer
    through sync_reason (a path that "could not be converted", paused only
    at the bound); the pause on the whole sentence (the line carries S1
    whole)."""
    import io
    error = f15_refusal("a.tex")
    brief = F15_SYNCTEX_BRIEF % "a.tex"
    answer = V._lookup_answer(("raised", error))
    s = Scene(sidecar=True, needles={p: 1 for p in range(8)}, n_pages=8)
    try:
        lst = s.lst()
        lst.panel.height = 30
        M.tick()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            s.look.pending.pop(0)(answer)
        head = lst._head_text()
        lines = [line for line in out.getvalue().splitlines() if line]
        check("M10 the answer: failed, S1, cause distro, its bar form",
              tuple(answer) == ("failed", str(error), "", "distro", brief),
              repr(answer))
        check("M10 paused at once on S1's bar form, no retry",
              lst.pause == ("distro", brief)
              and brief in head and str(error) not in head
              and "retry" not in head
              and "Find All again" not in head
              and lst.sources.get(0, (None,))[0] == "failed", head)
        check("M10 the console: the lookup's line and the pause's, once each",
              lines == ["PdfPane: SyncTeX lookup failed -- " + str(error),
                        "PdfPane: Find All's source links paused -- "
                        + str(error)], repr(lines))
        rows = rows_text(lst.panel)
        check("M10 the row reads lookup failed",
              any(M.LOOKUP_FAILED in line for line in rows), repr(rows[:6]))
    finally:
        s.close()


@row("M10s")
def _():
    """F15, his "shorter line" (2026-11-24): forward and inverse search
    refused by the synctex S1 -- forward through the real to_tool of a
    Debian .tex, inverse a lookup raising the S1 of a Debian PDF -- say
    "PdfPane: SyncTeX failed (<its bar form>)" on the bar, and the console
    says S1 whole. Revert: declined.reason without the brief (the bar
    carries S1 whole)."""
    import io
    window = FakeWindow()
    view, v, sidecar = sync_viewer(window, "m10s doc.pdf")
    real_tool = V.synctex_tool
    out = io.StringIO()
    try:
        V.synctex_tool = lambda: F15_SYNCTEX
        with f15_windows(["Ubuntu-F15"]), contextlib.redirect_stdout(out):
            v._run_forward(v.doc_gen, "\\\\wsl.localhost\\Debian\\home\\u\\"
                           "a.tex", 3, 1, False)
            sublime.drain()
        forward = view._st.get("pdfpane_sync")
        view._st.pop("pdfpane_sync", None)
        refusal = f15_refusal("a.pdf")

        def refused(*a, **k):
            raise refusal
        v._lookup_source = refused
        with contextlib.redirect_stdout(out):
            v._run_inverse(v.doc_gen, 0, 1.0, 1.0)
            sublime.drain()
        inverse = view._st.get("pdfpane_sync")
        printed = out.getvalue()
        check("M10s forward and inverse: the bar form on the bar",
              forward == "PdfPane: SyncTeX failed (%s)"
              % (F15_SYNCTEX_BRIEF % "a.tex")
              and inverse == "PdfPane: SyncTeX failed (%s)"
              % (F15_SYNCTEX_BRIEF % "a.pdf"), repr((forward, inverse)))
        check("M10s forward and inverse: S1 whole on the console",
              "PdfPane: SyncTeX failed -- " + F15_SYNCTEX_S1 % "a.tex"
              in printed
              and "PdfPane: SyncTeX failed -- " + F15_SYNCTEX_S1 % "a.pdf"
              in printed, printed[-800:])
    finally:
        V.synctex_tool = real_tool
        done_closing(v)
        os.remove(sidecar)


WSL_NO_DISTRO = ("Windows Subsystem for Linux has no installed "
                 "distributions.\r\n")


def fake_wsl_candidate():
    """A synctex candidate that is wsl.exe saying, in UTF-16 on stdout,
    that it has no distro (renderer._decode's docstring), rc 1."""
    script = os.path.join(TMP, "fake wsl.py")
    with open(script, "w") as f:
        f.write("import sys\nsys.stdout.buffer.write(%r)\nsys.exit(1)\n"
                % WSL_NO_DISTRO.encode("utf-16-le"))
    shell = os.path.join(TMP, "fake-wsl")
    with open(shell, "w") as f:
        f.write("#!/bin/sh\nexec %s '%s' \"$@\"\n" % (sys.executable, script))
    os.chmod(shell, 0o755)
    return shell


@row("R11-F2")
def _():
    """A probe that FAILED (the coordinator's call on review 11's F2):
    wsl.exe's own diagnostic is the reason, its first line, path-free and
    short; the probe is not cached; synctex_path is SET here (a native
    fake), and its own reasons are all WSL's diagnostic, so Find All
    pauses with `WSL could not be asked for synctex_path (<reason>) -- see
    "PdfPane: SyncTeX status", then Find All again` (`setting_probe`, tool
    trouble R3-10a; F6's mixed case); inverse search says `SyncTeX failed
    (<that line>)`; a UTF-16 line on a `-v`'s STDERR alone is no failure
    (F3). Reverts: the failure read as a retry-able lookup; the generic
    reason."""
    shell = fake_wsl_candidate()
    line = WSL_NO_DISTRO.strip()
    real_settings = V.settings

    class Settings(dict):
        def get(self, key, default=None):
            return shell if key == "synctex_path" else dict.get(
                self, key, default)
    s = Scene(sidecar=True, needles={p: 1 for p in range(4)}, n_pages=4)
    try:
        V.settings = lambda: Settings()
        V.forget_synctex()
        probe = V.synctex_probe()
        known = V.synctex_known()[0]
        check("R11-F2 the probe failed with wsl.exe's own line, not cached",
              probe == ("failed", None, line) and known == "unknown",
              repr((probe, known)))
        answer = V._lookup_answer(("tool",))
        lst = s.lst()
        M.tick()
        s.look.pending.pop(0)(answer)
        head = lst._head_text()
        check("R11-F2 Find All: `WSL could not be asked for synctex_path "
              "(<line>) -- see \"PdfPane: SyncTeX status\", then Find All "
              "again`",
              "source links: WSL could not be asked for synctex_path (%s) -- "
              "see \"PdfPane: SyncTeX status\", then Find All again" % line
              in head and "to retry" not in head and "install it" not in head,
              head)
        s.v._sync_missing_tool()
        said = s.view._st.get("pdfpane_sync") or ""
        check("R11-F2 inverse search: SyncTeX failed (<that line>)",
              said == "PdfPane: SyncTeX failed (%s)" % line, repr(said))
        check("F3 a `-v`'s UTF-16 stderr alone is no failure",
              R._probe_failure(1, b"", "a warning\r\n".encode("utf-16-le"),
                               None) is None, "")
    finally:
        V.settings = real_settings
        V.forget_synctex()
        s.close()


WSL_DE = os.path.join(PKG, "tests", "fixtures", "wsl-nodistro.stdout")


@row("W1")
def _():
    """wsl.exe's diagnostic in his UI language (rig wsl-diag, his machine's
    captured bytes: German, UTF-16LE, rc -1): the reason is its first line
    cut at a word with "…", and the console detail is the whole diagnostic,
    the language-independent error code included -- in run_synctex, in the
    probe's reason, and in Find All's console line. Reverts: a mid-word
    cut; no detail."""
    import io
    import contextlib
    data = open(WSL_DE, "rb").read()
    said = R.wsl_line(data)
    check("W1 the first line cut at a word, the whole text as detail",
          str(said) == "Es ist keine Distribution mit dem angegebenen Namen…"
          and "Fehlercode: Wsl/Service/WSL_E_DISTRO_NOT_FOUND" in said.detail
          and "github.com/microsoft/WSL/issues" in said.detail,
          repr((str(said), said.detail)))
    script = os.path.join(TMP, "fake wsl de.py")
    with open(script, "w") as f:
        f.write("import sys\nsys.stdout.buffer.write(%r)\nsys.exit(1)\n"
                % data)
    spec = R.ToolSpec("synctex", [sys.executable, script], "native",
                      "synctex 1.5")
    problem = V.run_synctex(spec, ["edit", "-o", "x"])[1]
    reason = R._probe_failure(4294967295, data, b"", None)
    check("W1 run_synctex and the probe: that reason, the code in detail",
          problem == str(said) and reason == str(said)
          and "WSL_E_DISTRO_NOT_FOUND" in getattr(problem, "detail", "")
          and "WSL_E_DISTRO_NOT_FOUND" in getattr(reason, "detail", ""),
          repr((problem, reason)))
    s = Scene(sidecar=True, needles={p: 1 for p in range(4)}, n_pages=4)
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            s.lst()._failed(0, ("failed", str(said), said.detail, "probe"))
        check("W1 Find All's console line carries the error code",
              "WSL_E_DISTRO_NOT_FOUND" in out.getvalue(), out.getvalue())
    finally:
        s.close()


@row("R11-F5")
def _():
    """A caller that waited for a running probe gets the runner's own
    result (review 11, F5): here the runner found the tool and its distro
    ask failed -- present, not "failed / timed out". Revert: the waiter
    told a generic failure."""
    spec = R.ToolSpec("synctex", ["wsl.exe", "-e", "synctex"], "wsl",
                      "synctex 1.5")
    results = []

    def slow(name, override=None, probe_login_shell=True, report=None, **kw):
        time.sleep(0.4)
        return spec

    def distro(report=None):
        if report is not None:
            report.append(R.Reason(R.NOT_NAMED))
        return ""
    try:
        V.find_tool = slow
        R.wsl_distro = distro
        R.forget_default()
        V.forget_synctex()
        threads = [threading.Thread(
            target=lambda: results.append(V.synctex_probe()))
            for _ in range(2)]
        threads[0].start()
        time.sleep(0.1)
        threads[1].start()
        for thread in threads:
            thread.join(10)
        check("R11-F5 the waiter has the runner's result",
              results == [("present", spec, None)] * 2, repr(results))
    finally:
        V.find_tool = REAL_FIND_TOOL
        R.wsl_distro = REAL_DISTRO
        R.forget_default()
        V.forget_synctex()


@row("R11-F6")
def _():
    """Forward and inverse search that RAISE say the exception's own
    message, as master did (review 11, F6: the short reasons are for run
    outcomes and Find All's rows). Revert: the short reason."""
    window = FakeWindow()
    view, v, sidecar = sync_viewer(window, "f6 doc.pdf")
    real_tool, real_run = V.synctex_tool, V.run_synctex
    message = "cannot use the UNC path \\\\srv\\x.tex from WSL"
    try:
        V.synctex_tool = lambda: R.ToolSpec("synctex", ["synctex"],
                                            "native", "synctex 1.5")

        def boom(*a, **k):
            raise R.RendererError(message)
        V.run_synctex = boom
        v._run_forward(v.doc_gen, SYNC_TEX, 3, 1, False)
        sublime.drain()
        forward = view._st.get("pdfpane_sync")
        v._lookup_source = boom
        v._run_inverse(v.doc_gen, 0, 1.0, 1.0)
        sublime.drain()
        inverse = view._st.get("pdfpane_sync")
        want = "PdfPane: SyncTeX failed (%s)" % message
        check("R11-F6 the exception's message, forward and inverse",
              forward == want and inverse == want, repr((forward, inverse)))
    finally:
        V.synctex_tool, V.run_synctex = real_tool, real_run
        done_closing(v)
        os.remove(sidecar)


@row("X5")
def _():
    """F2 and L8 (v3.14, v3.15): Find All with the probe not yet run, its
    re-list and its ticks: no probe on the UI thread; the column reserved;
    the first lookup's worker probes; with the tool absent the line says
    what helps and no row is answered; with it present the lookups run.
    Revert: synctex_tool() called on the UI thread."""
    on_ui = []
    main = threading.main_thread()

    def probe(answer):
        def find(name, override=None, probe_login_shell=True, report=None, **kw):
            if threading.current_thread() is main:
                on_ui.append(name)
            time.sleep(0.05)
            return answer
        return find
    sidecar = os.path.join(TMP, "fake doc.synctex.gz")
    open(sidecar, "wb").close()
    s = Scene(press=False)
    try:
        s.v.sync_sidecar = sidecar
        V.find_tool = probe(None)
        V.forget_synctex()
        s.find_all()
        lst = s.lst()
        for _ in range(20):
            M.tick()
            pump(s.v, 0.05)
        head = lst._head_text()
        check("X5 absent: nothing on the UI thread, the column, the line, "
              "no row answered", on_ui == [] and lst.reserved
              and M.PAUSED["tool"] in head and lst.sources == {},
              repr((on_ui, head)))
        spec = fake_synctex("x5", out=SYNC_BANNER + sync_record())
        V.find_tool = probe(spec)
        V.forget_synctex()
        s.window.panel = M.PANEL
        new_version(s.v)
        s.v._lists_reclaimed()
        settle(s.v, s.finished, 20)
        for _ in range(30):
            M.tick()
            pump(s.v, 0.05)
            if any(a[0] == "source" for a in lst.sources.values()):
                break
        check("X5 present: the lookups run, still nothing on the UI thread",
              on_ui == [] and any(a[0] == "source"
                                  for a in lst.sources.values()),
              repr((on_ui, lst.sources)))
    finally:
        V.find_tool = REAL_FIND_TOOL
        V.forget_synctex()
        s.close()
        os.remove(sidecar)


# ----------------------------------------------------------------------
# Find All again after Escape (the rig's *Second Find All parked step
# (9665ba4)*): every path a Find All takes drops the step its own
# start_search parked (I18), list_rebind's too. tab_probe.py runs the same
# rows in the tab form (RF1t-RF3t).
# ----------------------------------------------------------------------

def _spy_parked(v):
    """Record the step parked when each start_search returns: proof the
    row met the step it says is dropped."""
    parked = []
    start = v.start_search

    def spied(*args, **kwargs):
        line = start(*args, **kwargs)
        parked.append(v._pending_step)
        return line
    v.start_search = spied
    return parked


def _where(s):
    return (s.v.tab_place.current_page(), s.view.viewport_position()[1])


def _acted(s, *verbs):
    """`verbs` pressed in the PDF, in one tick as two quick keys are, the
    queue drained; nothing pumped after."""
    s.focus(s.view)
    for verb in verbs:
        F.act(s.window, verb)
    settle(s.v, lambda: not F._state(s.window).queue
           and not F._state(s.window).drain_armed, 5)


def refind_finished(scene, name):
    """A finished list held, the search cleared (Escape), the reader on p.
    37: Find All again takes List.again -> list_rebind (not list_open);
    no step stays pending, no cursor, no find line, and the deliveries
    after it move nothing. On 9665ba4 the view jumped to p. 4. Revert:
    list_rebind without _list_takes_search."""
    s = scene(needles={3: 1, 20: 1, 30: 1}, n_pages=40, press=False)
    field(s.window, "needle")
    try:
        s.v.tab_place.goto(26, remember=False)
        s.v.sync_wanted()
        s.focus(s.view)
        s.find_all()
        lst = s.lst()
        s.v.clear_search()                  # Escape
        s.v.tab_place.goto(37, remember=False)
        s.v.sync_wanted()
        before = _where(s)
        parked = _spy_parked(s.v)
        _acted(s, "all")
        check("%s again: the same list, live through list_rebind, the "
              "step it parked gone, no cursor" % name,
              lst is not None and s.lst() is lst and parked == [1]
              and s.v.list_live(lst.token) and s.v._pending_step is None
              and s.v.search is not None and s.v.search.cursor is None,
              "same=%s parked=%s live=%s pending=%s cursor=%s" % (
                  s.lst() is lst, parked,
                  lst is not None and s.v.list_live(lst.token),
                  s.v._pending_step,
                  s.v.search and s.v.search.cursor))
        pump(s.v, 1.0)
        sublime.drain_delayed()
        sublime.drain()
        check("%s again, then the deliveries: no jump, no cursor, no "
              "find line" % name,
              _where(s) == before and s.v.search.cursor is None
              and not unwrap(s.view)._st.get("pdfpane_find"),
              "where %s -> %s cursor=%s %r" % (
                  before, _where(s), s.v.search.cursor,
                  unwrap(s.view)._st.get("pdfpane_find")))
    finally:
        field(s.window, "needle")
        s.close()


def refind_stopped(scene, name):
    """Unchanged: a list stopped while it read (Escape), Find All again
    resumes it through list_open, which drops the step as on 9665ba4.
    Revert: list_open without _list_takes_search."""
    s = scene(needles={p: 1 for p in range(60)}, n_pages=60, press=False)
    field(s.window, "needle")
    try:
        s.backend.delay = 0.02
        s.v.tab_place.goto(26, remember=False)
        s.v.sync_wanted()
        _acted(s, "all")
        settle(s.v, lambda: s.lst() is not None
               and 5 < len(s.lst().rows) < 40, 20)
        lst = s.lst()
        s.v.clear_search()                  # Escape while it reads
        stopped = lst.status.state if lst.status is not None else None
        s.v.tab_place.goto(37, remember=False)
        s.v.sync_wanted()
        before = _where(s)
        parked = _spy_parked(s.v)
        _acted(s, "all")
        check("%s stopped, again: resumed through list_open, the step "
              "gone, no cursor" % name,
              stopped == listing.STOPPED and s.lst() is lst
              and parked == [1] and s.v._pending_step is None
              and s.v.search.cursor is None,
              "stopped=%s same=%s parked=%s pending=%s cursor=%s" % (
                  stopped, s.lst() is lst, parked, s.v._pending_step,
                  s.v.search.cursor))
        settle(s.v, s.finished, 30)
        check("%s stopped, again: it finishes, no jump, no cursor" % name,
              s.finished() and _where(s) == before
              and s.v.search.cursor is None,
              "finished=%s where %s -> %s cursor=%s" % (
                  s.finished(), before, _where(s), s.v.search.cursor))
    finally:
        field(s.window, "needle")
        s.close()


def refind_reader_step(scene, name):
    """The reader's own F3 step, parked, then Find All on the same query
    (stale find line route 22). (a) A new list (list_open): the step goes,
    the cursor's line -- as on 9665ba4. (b) A finished list held, after
    Escape (list_rebind): the same now; on 9665ba4 the step stayed parked
    and landed (the view went to p. 4)."""
    for arm in ("new list", "held list"):
        s = scene(needles={3: 1, 20: 1, 30: 1}, n_pages=40, press=False)
        field(s.window, "needle")
        try:
            s.v.tab_place.goto(26, remember=False)
            s.v.sync_wanted()
            if arm == "held list":
                s.focus(s.view)
                s.find_all()
                s.v.clear_search()          # Escape
                s.v.tab_place.goto(37, remember=False)
                s.v.sync_wanted()
            lst = s.lst()
            before = _where(s)
            parked = _spy_parked(s.v)
            _acted(s, "next", "all")        # F3, and Find All before it lands
            listed = s.lst()
            check("%s reader's F3 step, %s: parked, then gone at Find All, "
                  "no cursor" % (name, arm),
                  parked == [1] and listed is not None
                  and (listed is lst) == (arm == "held list")
                  and s.v._pending_step is None
                  and s.v.search.cursor is None,
                  "parked=%s same=%s pending=%s cursor=%s" % (
                      parked, listed is lst, s.v._pending_step,
                      s.v.search.cursor))
            settle(s.v, s.finished, 20)
            pump(s.v, 0.5)
            check("%s reader's F3 step, %s: nothing lands" % (name, arm),
                  _where(s) == before and s.v.search.cursor is None,
                  "where %s -> %s cursor=%s" % (before, _where(s),
                                                s.v.search.cursor))
        finally:
            field(s.window, "needle")
            s.close()


@row("RF1")
def _():
    refind_finished(Scene, "RF1")


@row("RF2")
def _():
    refind_stopped(Scene, "RF2")


@row("RF3")
def _():
    refind_reader_step(Scene, "RF3")


def run(rows):
    """Run `rows` (name, function), those named on the command line or
    all; the probe's folder removed after. tab_probe.py runs its own rows
    through this, on this probe's fakes."""
    try:
        for name, function in rows:
            if not ONLY or name in ONLY:
                try:
                    function()
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    check("%s raised" % name, False, repr(e))
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print()
    print("FAILED: %s" % FAIL if FAIL else "all passed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    run(ROWS)

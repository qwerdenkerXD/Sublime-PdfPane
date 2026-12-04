"""A restored tab sleeps until it is seen (#6, the idle-lazy design, sections
4 and 5): rows L1-L14 (L11-L13: the review's V-1 to V-3, round 2; L14: the re-review's R-1).

attach(view, restored=True) -- rebuild_views at a restart or a plugin
reload, loaded_keyed for a project's tab -- sleeps a tab no view of whose
buffer is in sight and which holds no unwritten marks: its Viewer made and
registered, nothing started, its carry held. It wakes at its activation
(W1), when S finds it in sight (W2), at an open of its document (W3), at a
"loading" verdict outside the save net (W4) and at a Find All list's Enter
(W5); the wake re-runs attach.

The fake Sublime is matches_probe's (its rows left out): windows with
groups and selected sheets, the real listener's on_activated through
focus_view, the real Find All panel. The renderer counts its geometry reads
(a load's read); a carried tab is laid out from its carry with none.

Every row runs on the base (6e9c01b, no #6) too: there a restored tab is
read at once, so a row whose setup needs an asleep tab is red at that
precondition, and says so.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 sleep_probe.py
"""
import contextlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
_src = open(os.path.join(HERE, "matches_probe.py")).read()
_src = _src[:_src.index('@row("L1")')]
sys.argv[1:] = []                       # matches_probe's ONLY: none
exec(compile(_src, "matches_probe_head", "exec"))

from PdfPane.core import savenet  # noqa: E402

FAIL = []
# No project in these windows (matches_probe sets it per window where a
# prepare_view runs).
FakeWindow.project_data = lambda self: None


def _select_sheets(self, sheets):
    """Window.select_sheets: these sheets selected, in their groups."""
    ids = {sheet.id() for sheet in sheets}
    for group, views in self.groups.items():
        self.selected[group] = {v.id() for v in views if v.id() in ids}


if not hasattr(FakeWindow, "select_sheets"):
    FakeWindow.select_sheets = _select_sheets


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class Counting(GeometryBackend):
    """The geometry reads counted, by file name."""

    def __init__(self, n=12):
        GeometryBackend.__init__(self, n=n)
        self.read = []

    def geometry(self, path, password=None, progress=None):
        self.read.append(os.path.basename(path))
        return GeometryBackend.geometry(self, path, password, progress)


def at_row(s, index):
    """matches_probe's: the caret onto row `index`, as a key moves it."""
    s.panel().press(index + M.List.FIRST_ROW_LINE)
    caret_tick()


def asleep(view):
    v = V.for_view(view)
    return v is not None and bool(getattr(v, "asleep", None))


def loaded(view):
    v = V.for_view(view)
    return v is not None and v.layout is not None


def wait(until, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.005)
    sublime.drain()
    return until()


def fresh_world():
    """No Viewer, nothing tried or carried, the tick stopped: a new plugin
    host's first moment."""
    for v in list(V.VIEWERS.values()):
        try:
            v.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    V._tried.clear()
    V._carried.clear()
    V._tried_before.clear()
    V._viewed_before.clear()
    sublime._windows[:] = []
    sublime._made[:] = []               # the editor's catch-all lists none
    sublime._pending[:] = []
    del sublime._delayed[:]
    V._ticking = False
    if hasattr(V, "_seen_before"):
        V._seen_before = frozenset()


def world(names, front, backend=None, n=12):
    """A window holding a PDF tab per name -- `front` selected and focused
    first, the others behind it -- and the renderer. {name: view}."""
    fresh_world()
    backend = backend or Counting(n)
    V._backend, V._backend_error = backend, None
    window = FakeWindow()
    views = {}
    for name in names:
        view, _path = pdf_view(name)
        window.add(view, select=(name == front))
        views[name] = view
    sublime._made[:] = []               # only `window` lists them
    if front is not None:
        window._front = views[front]
        window._focused = views[front]
    return window, views, backend


def restart(views):
    """rebuild_views, as plugin_loaded runs it, and every read it started
    landed. The console's lines, as one string."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        V.rebuild_views()
        wait(lambda: all(loaded(view) or asleep(view)
                         or V.for_view(view) is None
                         for view in views.values()))
    sys.stdout.write(said.getvalue())
    return said.getvalue()


def page_of(view):
    v = V.for_view(view)
    return v.place(view).reader_anchor()[0] + 1


def carried_for(name, page=5):
    """A plugin reload's carry for a tab of `name` (V.carry_out of a loaded
    Viewer of it, as plain data) and its place, the generation gone."""
    window, views, _b = world([name], name)
    restart(views)
    view = views[name]
    v = V.for_view(view)
    v.tab_place.goto(page, remember=False)
    out = V.carry_out(vouched=True)
    return view.settings().get("pdf_pane_anchor"), \
        json.loads(json.dumps(V._require_plain(out[view.id()], "carry")))


# ======================================================================== L1
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
said = restart(views)
check("L1 restart, A in sight, clean B hidden: one geometry read (A's)",
      backend.read == ["a.pdf"] and asleep(views["b.pdf"]),
      "reads %r, B asleep %r" % (backend.read, asleep(views["b.pdf"])))
check("L1 the console says B sleeps",
      "PdfPane: b.pdf sleeps until seen" in said, repr(said[-200:]))
# AS-6: a clean restore Sublime read from the file holds the PDF's bytes.
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
b = views["b.pdf"]
b.text = "%PDF-1.4 the file's own bytes\n%%EOF\n"
b._starts = None
said = restart(views)
check("L1 (AS-6) B's buffer held the file's bytes: taken out, clean",
      asleep(b) and b.size() == 0 and not b.is_dirty()
      and "sleeps until seen (its file's bytes taken out)" in said,
      "size %d, dirty %r" % (b.size(), b.is_dirty()))


# ======================================================================== L2
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
b = views["b.pdf"]
b.settings().set("pdf_pane_page", 5)
restart(views)
was_asleep, reads = asleep(b), list(backend.read)
window.focus_view(b)                    # his click: on_activated
wait(lambda: loaded(b))
check("L2 activating B starts its read; B lands at its stored page",
      was_asleep and backend.read == reads + ["b.pdf"] and loaded(b)
      and page_of(b) == 5,
      "asleep before %r, reads %r -> %r, at p.%s" % (
          was_asleep, reads, backend.read,
          page_of(b) if loaded(b) else None))


# ======================================================================== L3
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
b = views["b.pdf"]
restart(views)
was_asleep = asleep(b)
clone = b.clone()
window.add(clone, select=False)
window.selected[0] = {views["a.pdf"].id(), clone.id()}  # Split View, no
V._tick()                                               # activation
sublime.drain()
woken = V.for_view(b) is not None and not asleep(b)
wait(lambda: loaded(b))
check("L3 B's clone in sight with no activation: woken within one tick",
      was_asleep and woken and loaded(b),
      "asleep before %r, woken %r" % (was_asleep, woken))


# ======================================================================== L4
def open_at_page_5(carried):
    """open_at(B, page 5) on asleep B (or carried B): what ran, in order."""
    window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
    b = views["b.pdf"]
    if carried:
        _anchor, carry = carried_for("b.pdf", page=2)
        window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
        b = views["b.pdf"]
        V.carry_in({b.id(): carry})
    restart(views)
    was_asleep = asleep(b)
    log = []
    focus = window.focus_view

    def focus_view(view):
        log.append(("focus", unwrap(view).id()))
        focus(view)
    window.focus_view = focus_view

    def ready():
        log.append(("ready", loaded(b)))
    P.open_at(window, V.for_view(b).path, page=5, on_ready=ready)
    wait(lambda: any(entry[0] == "ready" for entry in log))
    sublime.drain()
    readies = [entry for entry in log if entry[0] == "ready"]
    focused = [i for i, entry in enumerate(log)
               if entry == ("focus", b.id())]
    ok = (was_asleep and len(readies) == 1 and readies[0][1]
          and focused and focused[0] < log.index(readies[0])
          and loaded(b) and page_of(b) == 5)
    return ok, "asleep before %r, log %r, at p.%s" % (
        was_asleep, log, page_of(b) if loaded(b) else None)


for carried in (False, True):
    ok, detail = open_at_page_5(carried)
    check("L4 open_at(B, 5) on asleep%s B: on_ready once, after the load "
          "and the focus; B at p.5" % (" carried" if carried else ""),
          ok, detail)


# ======================================================================== L5
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
b = views["b.pdf"]
b.settings().set("pdf_pane_pending", [{
    "op": "add", "text": None, "page": 0, "kind": "Highlight",
    "rects": [[72.0, 72.0, 200.0, 90.0]], "contents": "",
    "colour": [1.0, 0.9, 0.0], "serial": "a-pending-mark"}])
restart(views)
check("L5 a hidden B with unwritten marks loads at restore (does not "
      "sleep)", "b.pdf" in backend.read and not asleep(b) and loaded(b),
      "reads %r, asleep %r" % (backend.read, asleep(b)))


# ======================================================================== L6
anchor, carry = carried_for("b.pdf", page=4)
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
b = views["b.pdf"]
b.settings().set("pdf_pane_anchor", anchor)
V.carry_in({b.id(): json.loads(json.dumps(carry))})
restart(views)
was_asleep = asleep(b)
out = {key: json.loads(json.dumps(V._require_plain(value, "carry")))
       for key, value in V.carry_out(vouched=True).items()}
handed = out.get(b.id())
# The next generation: VIEWERS empty, the carry handed in, rebuild_views.
for v in list(V.VIEWERS.values()):
    v.close()
V.VIEWERS.clear()
V.carry_in(out)
restart(views)
again = asleep(b)
held = V.for_view(b).asleep[1] if again else None
check("L6 plugin reload with B asleep holding a carry: carry_out(B) is the "
      "carry handed; B asleep again",
      was_asleep and handed == carry and again and held == carry
      and b.settings().get("pdf_pane_anchor") == anchor,
      "asleep before %r, handed == carry %r, asleep again %r" % (
          was_asleep, handed == carry, again))


# ======================================================================== L7
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
b = views["b.pdf"]
restart(views)
was_asleep, reads = asleep(b), list(backend.read)
raised = None
try:
    window.remove(b)
    listener.on_pre_close(sublime.fresh(b))
    b.close()
    listener.on_close(sublime.fresh(b))
    sublime.drain()
except Exception as e:
    raised = e
check("L7 close of asleep B: no read, no raise",
      was_asleep and raised is None and backend.read == reads
      and V.for_view(b) is None,
      "asleep before %r, raised %r, reads %r -> %r" % (
          was_asleep, raised, reads, backend.read))


# ======================================================================== L8
fresh_world()
s = Scene()
try:
    lst = s.lst()
    rows = len(lst.rows) if lst else 0
    target = lst.rows[2] if rows > 2 else None
    s.v.tab_place.goto(1, remember=False)
    vcarry = {key: json.loads(json.dumps(V._require_plain(value, "carry")))
              for key, value in V.carry_out(vouched=True).items()}
    mcarry = json.loads(json.dumps(V._require_plain(M.carry_out(),
                                                    "matches")))
    M.shutdown()
    for v in list(V.VIEWERS.values()):
        v.close()
    V.VIEWERS.clear()
    # The next generation: the PDF hidden behind another tab.
    other, _path = pdf_view("l8 other.pdf")
    s.window.add(other, select=True)
    s.window._front = other
    V._backend, V._backend_error = GeometryBackend(n=12), None
    V.carry_in(vcarry)
    restart({"pdf": s.view, "other": other})
    was_asleep = asleep(s.view)
    M.carry_in(mcarry)
    lst = s.lst()
    BAR.messages[:] = []
    s.window.messages[:] = []
    s.focus(s.panel())
    at_row(s, 2)
    P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
    wait(lambda: loaded(s.view) and getattr(lst, "pending", None) is None, 5)
    sublime.drain()
    said = " | ".join(s.window.messages)
    v = V.for_view(s.view)
    shown = v.place(s.view).read_visible() if loaded(s.view) else None
    check("L8 (AS-3) a carried Find All list naming asleep B: Enter opens "
          "and lands on the row",
          was_asleep and target is not None and shown is not None
          and "not ready yet" not in said
          and shown[0] <= target.page <= shown[1],
          "asleep before %r, said %r, shows pp.%s, the row's p.%s" % (
              was_asleep, said,
              (shown[0] + 1, shown[1] + 1) if shown else None,
              target.page + 1 if target else None))
finally:
    lst = s.lst()
    if lst is not None:
        lst.retire(destroy=True)
    M.shutdown()


# ======================================================================== L9
for how in ("renamed", "deleted"):
    window, views, backend = world(["a.pdf", "l9 %s.pdf" % how], "a.pdf")
    b = views["l9 %s.pdf" % how]
    path = b.settings().get("pdf_pane_path")
    b.settings().set("pdf_pane_identity", savenet.identity_text(
        savenet.identity(os.stat(path))))
    restart(views)
    was_asleep = asleep(b)
    new = os.path.join(TMP, "l9 %s, now.pdf" % how)
    if how == "renamed":
        os.rename(path, new)
        b.file_name = lambda: new       # the side bar's rename names the tab
    else:
        os.remove(path)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        window.focus_view(b)
        wait(lambda: loaded(b) or V.for_view(b) is None)
        sublime.drain()
    sys.stdout.write(said.getvalue())
    open_still = b in window.groups[0] and b.is_valid()
    if how == "renamed":
        check("L9 (AS-1) B's file renamed while asleep: the wake follows it",
              was_asleep and loaded(b)
              and b.settings().get("pdf_pane_path") == new
              and V.for_view(b).path == new,
              "asleep before %r, path %r, loaded %r" % (
                  was_asleep, b.settings().get("pdf_pane_path"), loaded(b)))
        os.rename(new, path)
    else:
        check("L9 (AS-1) deleted while asleep: the tab stays, \"not there\"",
              was_asleep and open_still and V.for_view(b) is None
              and "not there" in b.get_status("pdfpane_err"),
              "asleep before %r, open %r, line %r" % (
                  was_asleep, open_still, b.get_status("pdfpane_err")))
        with open(path, "wb") as f:
            f.write(b"%PDF-1.4 the fake backend reads nothing here\n%%EOF\n")


# ======================================================================= L10
code = PdfTab()                          # a .tex in front, no PDF in sight
window, views, backend = world(["a.pdf", "b.pdf"], None)
window.add(code, select=True)
window._front = code
restart(views)
all_asleep = asleep(views["a.pdf"]) and asleep(views["b.pdf"])
ticking = V._ticking
window.selected[0] = {views["b.pdf"].id()}   # revealed, no activation
sublime.drain_delayed(limit=1)               # the tick, if one was posted
sublime.drain()
woken = V.for_view(views["b.pdf"]) is not None \
    and not asleep(views["b.pdf"])
wait(lambda: loaded(views["b.pdf"]))
check("L10 (AS-5) only asleep Viewers: the tick runs, and W2 wakes a "
      "revealed tab",
      all_asleep and ticking and woken and loaded(views["b.pdf"])
      and asleep(views["a.pdf"]),
      "all asleep %r, ticking %r, B woken %r" % (all_asleep, ticking,
                                                  woken))

# ======================================================================= L11
# The review's V-1: an open queued on a woken tab (after_landing) whose load
# fails is posted at the Viewer's close; the caller reads the state and says
# its own line.
class Failing(GeometryBackend):
    """A renderer whose read of `bad` fails as a broken file does."""

    def __init__(self, bad, n=12):
        GeometryBackend.__init__(self, n=n)
        self.bad = bad
        self.read = []

    def geometry(self, path, password=None, progress=None):
        self.read.append(os.path.basename(path))
        if os.path.basename(path) == self.bad:
            raise R.DamagedDocument("a file broken while its tab slept")
        return GeometryBackend.geometry(self, path, password, progress)


window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf",
                               backend=Failing("b.pdf"))
b = views["b.pdf"]
restart(views)
was_asleep = asleep(b)
log = []
P.open_at(window, V.for_view(b).path, page=5,
          on_ready=lambda: log.append((loaded(b), V.for_view(b))))
wait(lambda: bool(log), timeout=3.0)
sublime.drain()
open_still = b.is_valid() and any(b in group
                                  for group in window.groups.values())
line = b.get_status("pdfpane_err")
check("L11 (V-1) open_at(B, 5) on asleep B whose load fails: on_ready runs "
      "once, B kept with its line",
      was_asleep and log == [(False, None)] and open_still
      and "could not open b.pdf" in line,
      "asleep before %r, on_ready %r, open %r, line %r" % (
          was_asleep, log, open_still, line))

fresh_world()
s = Scene()
try:
    lst = s.lst()
    name = os.path.basename(s.v.path)
    vcarry = {key: json.loads(json.dumps(V._require_plain(value, "carry")))
              for key, value in V.carry_out(vouched=True).items()}
    mcarry = json.loads(json.dumps(V._require_plain(M.carry_out(),
                                                    "matches")))
    M.shutdown()
    for v in list(V.VIEWERS.values()):
        v.close()
    V.VIEWERS.clear()
    other, _path = pdf_view("l11 other.pdf")
    s.window.add(other, select=True)
    s.window._front = other
    V._backend, V._backend_error = Failing(name), None
    V.carry_in(vcarry)
    # The carry would lay it out without a read: this tab's file broke
    # while it slept, so its wake reads it.
    V._carried.pop(s.view.id(), None)
    restart({"pdf": s.view, "other": other})
    was_asleep = asleep(s.view)
    M.carry_in(mcarry)
    lst = s.lst()
    s.window.messages[:] = []
    BAR.messages[:] = []
    s.focus(s.panel())
    at_row(s, 2)
    P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
    wait(lambda: V.for_view(s.view) is None
         and getattr(lst, "pending", 1) is None, 3)
    sublime.drain()
    said = s.window.messages + BAR.messages
    own = s.view.get_status("pdfpane_err")
    front = V.front_view(s.window)
    # The tab's own line read: posted, or on its key with the tab in front.
    read = bool(own) and (own in said or (
        front is not None and front.id() == s.view.id()))
    check("L11 (V-1, F1) a carried Find All list's Enter on asleep B whose "
          "load fails: the open's ending runs; the tab's own line, never "
          "\"not ready yet\"",
          was_asleep and lst is not None and lst.pending is None
          and "could not open" in own and "Reload tries again" in own
          and read and not any("not ready yet" in x for x in said),
          "asleep before %r, pending %r, own %r, front %r, said %r" % (
              was_asleep, getattr(lst, "pending", None), own,
              front.id() if front is not None else None, said))
finally:
    lst = s.lst()
    if lst is not None:
        lst.retire(destroy=True)
    M.shutdown()


# ======================================================================= L12
# The review's V-2: asleep B's carried password reaches its heir, a hidden
# Split View clone, at B's close -- by the hook, and with no hook (the
# tick's liveness, _hand_on, adopt).
_anchor, carry = carried_for("b.pdf", page=2)
carry["password"] = "the carried secret"
for how in ("the hook", "no hook"):
    window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
    b = views["b.pdf"]
    clone = b.clone()
    window.add(clone, select=False)
    V.carry_in({b.id(): dict(carry)})
    restart(views)
    was_asleep = asleep(b)
    handed = []
    real_finish = V.finish_hand_over

    def finish(heir, password, place=None):
        handed.append(password)
        return real_finish(heir, password, place)

    V.finish_hand_over = finish
    try:
        window.remove(b)
        if how == "the hook":
            listener.on_pre_close(sublime.fresh(b))
            b.close()
            listener.on_close(sublime.fresh(b))
        else:
            V._seen_before = frozenset()
            V._tick()                   # Close Selected: S finds it gone
        sublime.drain()
    finally:
        V.finish_hand_over = real_finish
    check("L12 (V-2) asleep B's carried password reaches its heir (%s)" % how,
          was_asleep and handed == ["the carried secret"],
          "asleep before %r, handed %r" % (was_asleep, handed))


# ======================================================================= L13
# The review's V-3: a release event passes an asleep tab's pending record by
# (it waits where it stands) and releases the next buffer's.
window, views, backend = world(["a.pdf", "b.pdf"], "a.pdf")
a, b = views["a.pdf"], views["b.pdf"]
restart(views)
was_asleep = asleep(b)
asleep_record = declined.Record(b.id(), b.buffer_id(), 0, "save as")
other_record = declined.Record(a.id(), a.buffer_id(), -1, "save as")
V.ASKS.pending.clear()
V.ASKS.pending[b.buffer_id()] = asleep_record
V.ASKS.pending[a.buffer_id()] = other_record
V.ASKS.activated(a.id())
released = []
real_ask = V.ask_reload_after_save
V.ask_reload_after_save = lambda record: (released.append(record),
                                          real_ask(record))
try:
    V.release_asks()                    # one release event
    sublime.drain()
finally:
    V.ask_reload_after_save = real_ask
pending = list(V.ASKS.pending.values())
V.ASKS.pending.clear()
check("L13 (V-3) a release event passes asleep B's record by and releases "
      "the next buffer's",
      was_asleep and released[:1] == [other_record]
      and pending == [asleep_record],
      "asleep before %r, released %r, pending %r" % (
          was_asleep, [r.view_id for r in released],
          [r.view_id for r in pending]))

# ======================================================================= L14
# The re-review's R-1 (class 1): a forward search into an asleep B, and B's
# tab closed by its hook while the woken load runs. V-1's close tells the
# queued open; the forward search's ready then finds no tab, and must say
# nothing -- "could not open b.pdf" would be false: nothing failed, he closed
# it. (rereview/probes/rr_close_probe.py, arm X2.)
import threading  # noqa: E402


class GatedGeometry(GeometryBackend):
    def __init__(self, gated, n=12):
        GeometryBackend.__init__(self, n=n)
        self.gated = gated
        self.entered = threading.Event()
        self.release = threading.Event()

    def geometry(self, path, password=None, progress=None):
        if os.path.basename(path) == self.gated:
            self.entered.set()
            self.release.wait(10)
        return GeometryBackend.geometry(self, path, password, progress)


class Tex(BufferView):
    """A .tex view: the forward search's source."""
    def __init__(self, path):
        BufferView.__init__(self)
        self._path = path

    def file_name(self):
        return self._path

    def rowcol(self, point):
        return (2, 0)


gated = GatedGeometry("b.pdf")
window, views, _b = world(["a.pdf", "b.pdf"], "a.pdf", backend=gated)
b = views["b.pdf"]
restart(views)
was_asleep = asleep(b)
tex = Tex(os.path.join(TMP, "main.tex"))
window.add(tex, select=False)
target = V.for_view(b).path
real_resolve = V.resolve_pdf
V.resolve_pdf = lambda window, tex_path, head, override: target
try:
    window.messages[:] = []
    BAR.messages[:] = []
    P.PdfPaneForwardSearchCommand(tex).run(None, line=3)
    sublime.drain()
    entered = gated.entered.wait(5)
    before = len(list(window.messages) + list(BAR.messages))
    window.remove(b)
    listener.on_pre_close(sublime.fresh(b))
    b.close()
    listener.on_close(sublime.fresh(b))
    sublime.drain()
    gated.release.set()
    wait(lambda: False, 1.0)
    sublime.drain()
    after = (list(window.messages) + list(BAR.messages))[before:]
finally:
    V.resolve_pdf = real_resolve
    gated.release.set()
false_line = [m for m in after if "could not open" in str(m)]
check("L14 (R-1) a forward search into asleep B, B closed while it loads: "
      "no \"could not open\" said",
      was_asleep and entered and not false_line,
      "asleep %r, load entered %r, said after the close %r" % (
          was_asleep, entered, after))

fresh_world()
shutil.rmtree(TMP, ignore_errors=True)
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

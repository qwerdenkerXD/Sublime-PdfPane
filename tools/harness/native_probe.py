"""Native opening's adoption (C1; design v3.6 2.1, 2.2, 2.3), against the real
pdfpane.py and viewer.py, on savenet_probe's model plus its plants below. The
model's rows are not run here: the model is read up to its run section.

Each plant is a measured fact the model did not hold, which a revert of C1 needs
in order to fail (F5). native-open/build/reverts_table.py runs them:

  * set_name clears file_name() outside on_post_save (RN-1);
  * a view closed by ctrl+w answers is_valid() True (R17), and close takes a
    callback, called synchronously (P5b);
  * clear_undo_stack sets the save point: a clear on a dirty buffer reads clean
    (the model's own, design 1.2);
  * a shift+click by its direction (NO-FOCUS (a)): below the anchor the active
    view is the clicked file, above it the anchor, neither with an activation;
    a click and a ctrl+click activate it. Each row names its arm;
  * a text-decoded view's no-edit save rewrites its CRs (NO-TEXTSAVE (a));
  * open_file: a view in its read, loading and read-only, clean (E1's control),
    then its first read's on_load, which holds a setting set meanwhile (P4);
  * a close with no reopen in its callback loses a lone window (NO-LONE);
  * an edit promotes a preview (P1);
  * groups and the selection: open_file takes the focus, collapses its group's
    selection and raises its window, set_view_index collapses it too (P5, P18);
    select_sheets sets every group's (P5b-sel); an open dismisses a quick panel
    (W4);
  * the take-over's (~/.claude-scratch/pdfpane/takeover/design.md rev 2, 5;
    tk-ev x3, tk-proto, tk-ws, tk-sb2, 4215): P-NB, on_new_buffer INSIDE every
    open, the view in buffer.views() with a sheet and no window, and a posted
    tick before the read ends; a transient sheet's get_view_index is (group,
    -1) (R3); the start replays on_new_buffer for every buffer, a plugin reload
    nothing (R2). P-ACT, per arm: a click, double click, ctrl+click, right
    click, shift+click below, File > Open and a plugin's open_file activate
    the view after the tick, still loading; a shift+click above never; a Goto
    preview not until Enter; PdfPane's own open_file (to_sublime, Open as
    Text) inside the call; new_file activates its tab inside the call.
    P-STOP: a close stops a large file's read (no on_load); a small file's
    read may still bring on_load to the closed view (window None). P-WS: a
    project's scratch PdfPane tab comes back from the workspace's own copy:
    keyed, loading, then on_load with its page lines, never the PDF's bytes.
    The side bar's keyboard (KEYBOARD): new_file and focus_view take it,
    focus_side_bar gives it to the side bar (tk-sb, tk-sb2).
  * R-START's (~/.claude-scratch/pdfpane/coldstart/design.md rev 2.1, its
    rig P1/P2, 4215 + 4213): a start imports every plugin before api_ready,
    replays on_new_buffer, then calls every listener's on_init with the
    views not loading (started, start_init); a restart keeps every view's
    custom settings; a Split View clone has none at its birth and is
    activated before its on_clone (clone_seen); a click into another group
    gives a view of the buffer only its activation (other_group_view).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 native_probe.py [ROW ...]
"""
import contextlib
import os
import sys

_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "savenet_probe.py")
with open(_MODEL, encoding="utf-8") as _fh:
    _SOURCE = _fh.read().split(
        "# ------------------------------------------------------------------- run\n")[0]
exec(compile(_SOURCE, _MODEL, "exec"))
ROWS.clear()


# ------------------------------------------------------------------ the plants

IN_POST = [False]
_model_hook = hook


def hook(view, name):
    IN_POST[0] = name == "on_post_save"
    try:
        _model_hook(view, name)
    finally:
        IN_POST[0] = False


def _set_name(self, name):
    """RN-1: a changed caption clears the buffer's name, outside a save's post."""
    if name != self.caption and self.buf.name and not IN_POST[0]:
        self.buf.name = None
    self.caption = name


LONE_LOST = [False]
EMPTY_CLOSES = [False]          # close_windows_when_empty, one tab, no folder


def _close(self, on_close=None):
    """R17 and P5b: on_pre_close, gone from its window and buffer, is_valid()
    still True, then its callback inside the call. NO-LONE: the window goes if
    the callback left nothing in it."""
    CALLS.append(("close", self.id(), self.is_loading()))
    L.on_pre_close(self)
    if self in self.win.views_:
        self.win.views_.remove(self)
    # Buffer.views() still lists it until a later tick (R17's lingering; rig k5-f's
    # shape, 3/3: what the same tick reads of the buffer counts a closed view).
    sublime.set_timeout(lambda: self in self.buf.views
                        and self.buf.views.remove(self), 0)
    for chosen in _groups(self.win).values():
        if self.id() in chosen:
            chosen.remove(self.id())
    self.closed = True
    L.on_close(self)
    if on_close is not None:
        on_close(True)
    if EMPTY_CLOSES[0] and not self.win.views_:
        LONE_LOST[0] = True


def _window(self):
    # P-NB: inside on_new_buffer the view has a sheet and no window.
    return None if self.closed or not self.valid or not self.placed \
        else self.win


View.closed = False
View.placed = True
View.set_name = _set_name
View.close = _close
View.window = _window

CALLS = []                      # what an adoption does to its view, in order
REPLACED = []                   # the views a pdf_pane_replace ran in
_scratch, _run, _clear = View.set_scratch, View.run_command, View.clear_undo_stack


def _noted_scratch(self, flag):
    CALLS.append(("scratch", flag))
    _scratch(self, flag)


def _noted_run(self, name, args=None):
    if name == "pdf_pane_replace":
        CALLS.append(("replace", (args or {}).get("text")))
        REPLACED.append(self.id())
        self.semi = self.transient = False      # an edit promotes (P1)
    return _run(self, name, args)


def _noted_clear(self):
    CALLS.append(("clear",))
    _clear(self)


View.set_scratch, View.run_command = _noted_scratch, _noted_run
View.clear_undo_stack = _noted_clear

WINDOW_CALLS = []
_new_file, _focus = Win.new_file, Win.focus_view


def _noted_new_file(self, flags=0):
    WINDOW_CALLS.append("new_file")
    view = _new_file(self, flags)
    # P-ACT: new_file activates its tab inside the call, and takes the
    # keyboard from the side bar (tk-sb: the take's new_file ended the
    # browse; design 2.1 (3), 2.3 step 6).
    KEYBOARD[0] = view
    if L is not None:
        L.on_activated(view)
    return view


def _noted_focus(self, view):
    WINDOW_CALLS.append("focus_view")
    KEYBOARD[0] = view
    # A sheet not selected becomes the selection of its group (P5).
    if view.id() not in _groups(self).get(view.group, []):
        _groups(self)[view.group] = [view.id()]
    return _focus(self, view)


OPENED = []


def _groups(self):
    return self.__dict__.setdefault("selected", {})


def _in_group(self, group):
    return [view for view in self.views_ if view.group == group]


def _get_view_index(self, view):
    if view.transient:
        # R3 (MEASURED, tk-proto log): a transient sheet answers (group, -1).
        return view.group, -1
    return view.group, _in_group(self, view.group).index(view)


def _set_view_index(self, view, group, index):
    self.views_.remove(view)
    view.group = group
    peers = _in_group(self, group)
    at = self.views_.index(peers[index]) if index < len(peers) \
        else len(self.views_)
    self.views_.insert(at, view)
    _groups(self)[group] = [view.id()]      # P5: it undoes a selection


def _selected_sheets_in_group(self, group):
    chosen = _groups(self).get(group, [])
    return [view.sheet() for view in _in_group(self, group)
            if view.id() in chosen]


def _select_sheets(self, sheets):
    chosen = {sheet.id() for sheet in sheets}
    for group in range(self.groups):
        _groups(self)[group] = [view.id() for view in _in_group(self, group)
                                if view.id() in chosen]


def _bring_to_front(self):
    sublime._windows.remove(self)
    sublime._windows.insert(0, self)


def _show_quick_panel(self, *args, **kwargs):
    """Up only if Sublime would take the rows (v32-F1): their items kept."""
    self.quick_items = sublime.checked_quick_panel(*args, **kwargs)
    self.quick_up = True


def select(window, *views):
    """He selects `views`, in their groups."""
    for group in {view.group for view in views}:
        _groups(window)[group] = [view.id() for view in views
                                  if view.group == group]


def selected(window):
    return {group: sorted(ids) for group, ids in _groups(window).items() if ids}


View.group = 0
Win.groups = 1
Win.quick_up = False
Win.quick_items = None
# A transient sheet's view is listed only on request (P2).
Win.views = lambda self, include_transient=False: [
    view for view in self.views_ if view.valid
    and (include_transient or not view.transient)]
Win.num_groups = lambda self: self.groups
Win.views_in_group = lambda self, group: _in_group(self, group)
Win.get_view_index = _get_view_index
Win.set_view_index = _set_view_index
Win.selected_sheets_in_group = _selected_sheets_in_group
Win.select_sheets = _select_sheets
Win.bring_to_front = _bring_to_front
Win.show_quick_panel = _show_quick_panel


def _open_file(self, path, flags=0, group=-1):
    """Sublime's own open: its read in flight, then the first read's on_load.
    It takes the focus and raises its window (P5, P18), collapses its group's
    selection (P5b-sel) and dismisses a quick panel (W4)."""
    OPENED.append(path)
    self.quick_up = False
    _bring_to_front(self)
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    buf.encoding_read, buf.hexadecimal = WESTERN, False
    view = View(buf, self)
    view.group = max(group, 0)
    _groups(self)[view.group] = [view.id()]
    born(view)                          # P-NB: inside the call
    KEYBOARD[0] = view
    if L is not None:
        # P-ACT: PdfPane's own open_file (to_sublime, Open as Text) is
        # activated inside the call (tk-proto: +1.4 ms, inside the command).
        L.on_activated(view)

    def lands():
        if view.valid and not view.closed:
            read_ends(view, as_text_form(read(path)))
            L.on_load(view)
        else:
            late_load(view)
    sublime.set_timeout(lands, READ_MS[0])
    return view


Win.new_file, Win.focus_view, Win.open_file = (_noted_new_file, _noted_focus,
                                               _open_file)


# ------------------------------------------------- the take-over's plants

KEYBOARD = [None]           # a view, or "side bar": where the keys go
STOPS = [False]             # P-STOP: a close stops the read (a large file)
WINDOW_COMMANDS = []        # window.run_command calls of PdfPane's
_model_run_command = Win.run_command


def _window_run_command(self, name, args=None):
    """A window command run by code fires its hooks; focus_side_bar gives
    the side bar the keyboard (tk-sb2)."""
    WINDOW_COMMANDS.append(name)
    if L is not None:
        L.on_window_command(self, name, args)
    if name == "focus_side_bar":
        KEYBOARD[0] = "side bar"
    result = _model_run_command(self, name, args)
    if L is not None:
        L.on_post_window_command(self, name, args)
    return result


Win.run_command = _window_run_command


def born(view):
    """P-NB: Sublime makes the buffer: on_new_buffer, inside the open, the
    view among buffer.views() with a sheet and no window."""
    view.placed = False
    try:
        hook = getattr(L, "on_new_buffer", None)    # a base has none
        if hook is not None:
            hook(_BufferHandle(view.buf))
    finally:
        view.placed = True


def late_load(view):
    """P-STOP: the read of a view closed while loading. A large file's stops
    (no on_load); a small file's may still end, its on_load on the closed
    view, window() None (tk-proto: s.pdf, +16-34 ms, 3/3)."""
    if view.closed and view.is_loading() and not STOPS[0]:
        read_ends(view, as_text_form(read(view.file_name())))
        L.on_load(view)


def start_replay():
    """P-NB's start arm: a Sublime start replays on_new_buffer for every
    buffer (4215 on_api_ready -> on_init(None)); a plugin reload replays
    nothing to PdfPane (R2), so nothing else here calls this."""
    seen = set()
    for window in list(sublime._windows):
        for view in list(window.views_):
            hook = getattr(L, "on_new_buffer", None)
            if view.valid and view.buf.bid not in seen and hook is not None:
                seen.add(view.buf.bid)
                hook(_BufferHandle(view.buf))


def start_init():
    """R-START's start arm: after the replay, Sublime calls every
    listener's on_init with every window's views that are not loading,
    transient included (sublime_plugin.py 731-776), in the same init();
    then the ticks they posted."""
    views = [view for window in list(sublime._windows)
             for view in window.views(include_transient=True)
             if not view.is_loading()]
    L.on_init(views)
    sublime.drain()


def started(before_init=None):
    """A Sublime start (R-START): the plugin host's Viewers gone, the tabs
    and their settings as the session keeps them (rig P1), and a new host
    that imports boot.py BEFORE api_ready (so the generation's _at_start is
    its import's, W-1), with its plugin_loaded; then api_ready, the
    replay, on_init and their ticks. `before_init`: what the new host
    meets before its init (a location not answered yet)."""
    sublime_plugin.api_ready = False
    try:
        reloads.restart()
    finally:
        sublime_plugin.api_ready = True
    sublime.drain()
    if before_init is not None:
        before_init()
    start_replay()
    start_init()
    run_for(300)


def clone_seen(view):
    """Split View: the clone, activated before its on_clone (rigcheck-1017,
    measured); a clone carries no custom setting at its birth (rig P1)."""
    other = clone(view)
    WIN.active = other
    L.on_activated(other)
    L.on_clone(other)
    return other


def other_group_view(view):
    """A click into another group: a view of the same buffer with no
    on_load and no on_clone, only its activation (measured)."""
    other = clone(view)
    WIN.groups = max(WIN.groups, 2)
    other.group = 1
    WIN.active = other
    L.on_activated(other)
    return other


def front_file(name="notes.txt"):
    """His keyboard on another file, the one selected sheet of group 0: a
    PDF view opened before it is not in sight (in_sight, viewer.py
    1486-1501)."""
    front = tab(name)
    select(WIN, front)
    WIN.active = KEYBOARD[0] = front
    return front


def not_a_pdf(name):
    """A '.pdf' that is no PDF: a load of it fails (attack A's 132450)."""
    path = os.path.join(folder(), name)
    with open(path, "wb") as fh:
        fh.write(b"not a pdf, just text\n" * 40)
    return path


def workspace_tab(path, text="\n" * 18, window=None):
    """P-WS: a project's scratch PdfPane tab coming back from the
    workspace's own copy (tk-proto project-reopen): a new buffer with its
    keys, loading; then, ~12 ms later, on_load with its page lines (19
    characters), never the PDF's bytes. The view."""
    window = window or WIN
    buf = Buf(path, "", modified=False, scratch=True)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    view = View(buf, window)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    born(view)

    def lands():
        if view.valid and not view.closed:
            view.buf.text = text
            view.buf.loading = False
            L.on_load(view)
    sublime.set_timeout(lands, 12)
    return view


def prepared_order():
    """prepare_view's turn among CALLS."""
    real = V.prepare_view

    def noted(view, path):
        CALLS.append(("prepare",))
        return real(view, path)
    V.prepare_view = noted


def fresh():
    reset()
    WIN.groups, WIN.quick_up = 1, False
    WIN.__dict__.pop("selected", None)
    del CALLS[:], WINDOW_CALLS[:], OPENED[:], REPLACED[:], BEFORE_TICK[:]
    LONE_LOST[0] = EMPTY_CLOSES[0] = False
    del STARTS[:]
    KEYBOARD[0] = None
    STOPS[0] = False
    del WINDOW_COMMANDS[:], NATIVE[:]
    for table in ("_side_bar_has_keys", "_in_project_command",
                  "_wait_for_load"):
        getattr(P, table, set()).clear()    # (a base without the take-over)
    prepared_order()


ARMS = ("a click", "a ctrl+click", "a shift+click below", "a shift+click above",
        "File > Open")
#: Every arm of design 5 row 93 (tk-ev x3): the side bar's, File > Open, and
#: a plugin's open_file (flags 0, into group 2, SEMI_TRANSIENT|ADD).
ALL_ARMS = ARMS + ("a double click", "a right click", "open_file",
                   "open_file into group 2", "open_file SEMI|ADD")
#: P-ACT: the arms whose view is activated after the tick, still loading.
ACTIVATED = ("a click", "a double click", "a ctrl+click", "a right click",
             "a shift+click below", "File > Open", "open_file",
             "open_file into group 2", "open_file SEMI|ADD")
NATIVE = []                 # each open's Sublime view, in order
BEFORE_TICK = []            # each open's place, selection and focus at its tick


def opens(name, arm="a click", source=FIXTURE, encoding=WESTERN, data=None,
          early=True, big=False, path=None, before_tick=None):
    """Sublime opens `name` by `arm`, in the measured order (tk-ev x3): the
    buffer's on_new_buffer inside the open (P-NB), the posted tick (the
    take-over), the arm's activation after it (P-ACT), then the read's end
    and on_load -- for a closed view only a small file's (P-STOP; `big`: the
    close stopped it). `early` False: the read ends before the tick (the
    fallback's arm). An anchor is opened first for a shift+click or the
    SEMI|ADD pair. Clean while it reads: E1's control. (path, the tab --
    PdfPane's if it took the view, else Sublime's view -- the tab's state
    after the open); Sublime's view is NATIVE[-1]."""
    path = path or copy_of(name, source)
    if data is not None:
        with open(path, "wb") as fh:
            fh.write(data)
    anchor = None
    if arm == "open_file into group 2":
        WIN.groups = 2
        left = View(Buf(os.path.join(folder(), "left.txt"), "text\n"), WIN)
        select(WIN, left)
    if arm.startswith("a shift") or arm == "open_file SEMI|ADD":
        anchor = View(Buf(os.path.join(folder(), "anchor.txt"), "text\n"), WIN)
        WIN.active = KEYBOARD[0] = anchor
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    buf.encoding_read, buf.hexadecimal = encoding, encoding == HEX
    view = View(buf, WIN)
    NATIVE.append(view)
    view.semi = arm not in ("File > Open", "a double click", "open_file",
                            "open_file into group 2")
    if arm == "open_file into group 2":
        view.group = 1
    born(view)
    if anchor is not None:
        select(WIN, anchor, view)
    else:
        select(WIN, view)
    if arm == "a shift+click above":
        WIN.active = anchor             # the anchor keeps the keyboard
    else:
        KEYBOARD[0] = view
    STOPS[0] = big
    bytes_there = buffer_form(read(path), encoding)
    BEFORE_TICK.append(dict(place=WIN.get_view_index(view),
                            selected=selected(WIN), active=WIN.active,
                            anchor=anchor))
    if before_tick is not None:
        before_tick(view)
    if not early:
        read_ends(view, bytes_there)
        L.on_load(view)
    sublime.drain()                     # the tick
    if arm in ACTIVATED and V.live(view):
        activate(view)
    if view.is_loading():
        if V.live(view):
            read_ends(view, bytes_there)
            L.on_load(view)
        else:
            late_load(view)
    sublime.drain()
    tab = [other for other in WIN.views_ if other.valid and not other.closed
           and other.settings().get("pdf_pane_path") == path]
    tab = tab[0] if tab else view
    return path, tab, dict(size=tab.size(), key=tab.settings().get(
        "pdf_pane_path"), read_only=tab.is_read_only(),
        bytes=len(bytes_there), taken=tab is not view,
        native_closed=view.closed)


def untouched(view, text):
    return (not view.settings().get("pdf_pane_path") and view.buf.text == text
            and V.for_view(view) is None and "clear_undo_stack" not in view.commands)


# -------------------------------------------------------------------- the rows

@row(1)
def _():
    # C1 a, b, c, as the take-over left them (its design 2.3, 2.6; row 93 is
    # the shape): every arm: PdfPane's own tab, keyed and empty at the open,
    # Sublime's loading view closed; scratch < close < prepare, no blank and
    # no clear (a new buffer has no undo); file_name() the PDF (retarget),
    # the caption its name (K-CAP); its pages in that tab. Revert: the hook
    # out (row 93 (a)): taken at on_load instead.
    for arm in ARMS:
        fresh()
        path, view, at_return = opens("adopt %s.pdf" % arm[:7], arm)
        native = NATIVE[-1]
        check("row 1 (a) %s: PdfPane's tab, keyed, empty, Sublime's view "
              "closed" % arm, at_return["key"] == path
              and at_return["size"] == 0 and at_return["taken"]
              and at_return["native_closed"] and at_return["bytes"] > 0,
              repr(at_return))
        check("row 1 (b) %s: scratch < close < prepare; no blank, no clear"
              % arm, CALLS[:3] == [("scratch", True),
                                   ("close", native.id(), True),
                                   ("prepare",)]
              and ("clear",) not in CALLS and ("replace", "") not in CALLS,
              repr(CALLS[:5]))
        ok = wait_for(lambda: loaded(view))
        run_for(1500)
        check("row 1 (a) %s: its pages in the new tab; one Viewer, nothing "
              "reopened" % arm, ok and view.valid and not view.closed
              and not OPENED and STARTS == [view.id()],
              repr((WINDOW_CALLS, STARTS)))
        check("row 1 (a) %s: a full tab, as he accepted (Q2)" % arm,
              not view.semi and not view.transient)
        check("row 1 (c) %s: file_name() the PDF, the caption its name" % arm,
              view.file_name() == path
              and view.name() == os.path.basename(path),
              repr((view.file_name(), view.name())))
        check("row 1 (a) %s: clean, undo reaches no bytes" % arm,
              not view.is_dirty()
              and not any("%PDF" in text for text in view.buf.undo),
              repr((view.is_dirty(), len(view.buf.undo))))
    fresh()
    path, view, at_return = opens("adopt hex.pdf", "a click", encoding=HEX)
    check("row 1 (a) detected Hexadecimal: the same", at_return["key"] == path
          and at_return["size"] == 0 and at_return["taken"], repr(at_return))
    wait_for(lambda: loaded(view))
    run_for(500)


@row(2)
def _():
    # C1 d: each guard, as on_load returns and after. Reverts: each guard out.
    def stays(label, view):
        text = view.buf.text
        L.on_load(view)
        sublime.drain()
        run_for(200)
        check("row 2 (d) %s: stays Sublime's, the buffer as it was" % label,
              untouched(view, text) and not STARTS, repr((
                  view.settings().get("pdf_pane_path"), len(view.buf.text),
                  STARTS)))

    fresh()
    view = sublime_holds(copy_of("n1.txt"))
    stays("N1 another name", view)

    fresh()
    view = sublime_holds(copy_of("n2 declined.pdf"))
    view.settings().set("pdf_pane_declined", True)
    stays("N2 declined", view)

    fresh()
    V.settings().set("auto_open_pdfs", False)
    try:
        stays("N3 auto-open off", sublime_holds(copy_of("n3 off.pdf")))
    finally:
        V.settings().erase("auto_open_pdfs")

    fresh()
    view = sublime_holds(copy_of("n5 dirty.pdf"), dirty=True, text="his edit")
    stays("N5 dirty", view)

    fresh()
    view = sublime_holds(copy_of("n5 clone.pdf"))
    other = clone(view)
    stays("N5 another view of the buffer", other)

    fresh()
    view = sublime_holds(copy_of("n5 content.pdf"), text="\n" * 70)
    view.buf.read_only = True
    stays("N5 PdfPane's by content", view)

    # N6: a tab elsewhere answers, and this view goes.
    fresh()
    second = Win()
    path = copy_of("n6 elsewhere.pdf")
    tab, viewer = open_tab(path, win=second)
    view = sublime_holds(path)
    del WINDOW_CALLS[:]
    text = view.buf.text
    L.on_load(view)
    check("row 2 (d) N6: not blanked at the hook", untouched(view, text))
    sublime.drain()
    run_for(200)
    check("row 2 (d) N6 a tab in another window: it answers, this view goes",
          view.closed and V.for_view(tab) is viewer
          and "new_file" not in WINDOW_CALLS, repr(WINDOW_CALLS))
    sublime._windows.remove(second)
    second.views_[:] = []

    # N7: discovery has answered, with none: the offer; the tab stays.
    fresh()
    saved = V._backend, V._backend_error, V._discovery_started, P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, "none here", True
    P._offered_disable = False
    try:
        view = sublime_holds(copy_of("n7 no renderer.pdf"))
        stays("N7 no renderer", view)
        check("row 2 (d) N7: the report and the offer", P._offered_disable
              and any("no PDF renderer" in m for m in STATUS), repr(STATUS[-1:]))
    finally:
        V._backend, V._backend_error, V._discovery_started, \
            P._offered_disable = saved


@row(3)
def _():
    # C1 e, and RT2-1: not discovered yet is not "no renderer": adopted at once,
    # one Viewer however many attaches are queued (a Reload's). Revert: attach's
    # guard out (two Viewers).
    fresh()
    saved = V._discovery_started
    V._backend, V._backend_error, V._discovery_started = None, None, True
    try:
        path, view, at_return = opens("discovery.pdf")
        check("row 3 (e) discovery unanswered: adopted, waiting, no Viewer",
              at_return["key"] == path and at_return["size"] == 0
              and V.for_view(view) is None and not STARTS, repr(at_return))
        V.with_backend(lambda: V.attach(view, on_error=P._adoption_failed))
        V._discovered(BACKEND, None)
        sublime.drain()
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started = saved
    wait_for(lambda: loaded(view))
    check("row 3 (e) a second attach queued: one Viewer", STARTS == [view.id()],
          repr(STARTS))


@row(4)
def _():
    # C1 f: closed during the wait or the load (ctrl+w: is_valid() still True,
    # R17): nothing made, nothing reopened. Reverts: V.live -> is_valid, each.
    fresh()
    saved = V._discovery_started
    V._backend, V._backend_error, V._discovery_started = None, None, True
    try:
        path, view, at_return = opens("closed waiting.pdf")
        view.close()
        check("row 4 (f) the plant: closed, is_valid() still True",
              view.is_valid() and not V.live(view))
        V._discovered(BACKEND, None)
        sublime.drain()
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started = saved
    run_for(500)
    check("row 4 (f) closed in the wait: no Viewer, no start, nothing reopened",
          not STARTS and V.for_view(view) is None and not OPENED, repr(STARTS))

    fresh()
    BACKEND.gate.clear()
    path, view, at_return = opens("closed loading.pdf")
    sublime.drain()
    view.close()
    BACKEND.geometry_fails = True
    BACKEND.gate.set()
    run_for(1000)
    time.sleep(0.3)
    run_for(1000)
    BACKEND.geometry_fails = False
    check("row 4 (f) closed in the load, and it fails: nothing reopened",
          not OPENED, repr(OPENED))

    # A close with no hook at all (Close Selected Tabs, lingering as R17's): its
    # load still answers, into _adoption_failed.
    fresh()
    BACKEND.gate.clear()
    path, view, at_return = opens("closed no hook.pdf")
    sublime.drain()
    hookless_close(view, "nein", lingering=True)
    BACKEND.geometry_fails = True
    BACKEND.gate.set()
    run_for(1000)
    time.sleep(0.3)
    run_for(1000)
    BACKEND.geometry_fails = False
    check("row 4 (f) closed with no hook, and its load fails: nothing reopened",
          view.is_valid() and not V.live(view) and not OPENED, repr(OPENED))
    orphan = V.VIEWERS.pop(view.id(), None)
    if orphan is not None:
        orphan.close()


@row(5)
def _():
    # C1 g: locked: asked in place, by the arm: in front at once; a shift+click
    # above: its line, no prompt, asked at his click. Escape keeps the tab; Enter
    # gives pages. Linearized: the same. Revert: _adoption_failed gives a locked
    # one back (the tab closes).
    def locked(arm, name, linearized=False):
        fresh()
        source = encrypted(name, linearized=linearized)
        path, view, at_return = opens(name, arm, source=source)
        check("row 5 (g) %s: adopted, the same view" % arm,
              at_return["key"] == path and at_return["size"] == 0)
        return path, view

    def said_locked(view):
        return err(view).endswith("needs a password -- PdfPane: Reload asks for "
                                  "it") or view.get_status("pdfpane_err")

    for arm in ("a click", "a ctrl+click", "a shift+click below"):
        path, view = locked(arm, "locked %s.pdf" % arm[:7])
        asked = wait_for(lambda: PANELS.up is not None, 10)
        check("row 5 (g) %s: one prompt, with the line" % arm,
              asked and len(PANELS.shown) == 1 and said_locked(view),
              repr((PANELS.shown, err(view))))
        PANELS.cancel()
        sublime.drain()
        check("row 5 (g) %s: Escape keeps the tab, locked, with its line" % arm,
              not view.closed and view.id() in V._locked
              and not OPENED and said_locked(view), repr(OPENED))

    path, view = locked("a shift+click above", "locked above.pdf")
    run_until = wait_for(lambda: view.id() in V._locked, 10)
    run_for(500)
    # In real time, for the probe's thread: a prompt could still be coming.
    wait_for(lambda: PANELS.up is not None, 3)
    check("row 5 (g) a shift+click above: the line on the tab, no prompt, no ask "
          "under way", run_until and not PANELS.shown and said_locked(view)
          and not P._SLOT and not P._CHECKING, repr((PANELS.shown, P._SLOT)))
    activate(view)
    ticks()
    asked = wait_for(lambda: PANELS.up is not None, 10)
    check("row 5 (g) a shift+click above: asked at his click", asked,
          repr(PANELS.shown))
    PANELS.answer(PASSWORD)
    ok = wait_for(lambda: loaded(view), 20)
    check("row 5 (g) Enter: pages in that same tab", ok and view.valid
          and not OPENED, repr(OPENED))
    run_for(500)

    path, view = locked("a click", "locked linear.pdf", linearized=True)
    wait_for(lambda: PANELS.up is not None, 10)
    check("row 5 (g) linearized: the same", PANELS.up is not None
          and not view.closed)
    PANELS.cancel()
    sublime.drain()

    # The open route's prompt: its Cancel's one line (2.4).
    fresh()
    path = encrypted("locked open route.pdf")
    P.open_at(WIN, path)
    wait_for(lambda: PANELS.up is not None, 10)
    PANELS.cancel()
    sublime.drain()
    check("row 5 the open route's Cancel: \"X needs a password\", no \"stays "
          "closed\"", "PdfPane: locked open route.pdf needs a password" in STATUS
          and not any("stays closed" in m for m in STATUS), repr(STATUS[-2:]))


@row(6)
def _():
    # 2.3: a failed load: the view closed and Sublime's back, declined, its first
    # read leaving it alone; the line. A widget holding the keyboard: kept. K2
    # inside to_sublime. Reverts: declined not set (it adopts again, and again);
    # the widget test out; may_close out.
    fresh()
    BACKEND.geometry_fails = True
    path, view, at_return = opens("failed.pdf")
    wait_for(lambda: OPENED or view.id() in V._tried and not V.for_view(view),
             10)
    wait_for(lambda: OPENED, 5)
    BACKEND.geometry_fails = False
    run_for(200)
    reopened = [v for v in WIN.views_ if v.file_name() == path]
    check("row 6 failed: closed, one reopened, declined, unkeyed",
          view.closed and OPENED == [path]
          and len(reopened) == 1
          and reopened[0].settings().get("pdf_pane_declined")
          and not reopened[0].settings().get("pdf_pane_path"), repr(OPENED))
    check("row 6 failed: the bytes back, no second adoption, the line",
          reopened and reopened[0].size() > 0 and len(STARTS) == 1
          and any("could not open failed.pdf" in m for m in STATUS),
          repr((STARTS, STATUS[-1:])))

    # A lone tab: the reopen is inside the callback (NO-LONE).
    fresh()
    EMPTY_CLOSES[0] = True
    BACKEND.geometry_fails = True
    path, view, at_return = opens("lone.pdf")
    wait_for(lambda: OPENED, 10)
    BACKEND.geometry_fails = False
    check("row 6 a lone tab: the window lives", OPENED and not LONE_LOST[0],
          repr(LONE_LOST))
    EMPTY_CLOSES[0] = False
    run_for(200)

    # A widget holds the keyboard when the load fails: kept, with its line
    # (P5b). The take's new_file took the keyboard (P-ACT), so the widget is
    # one he went into while the new tab loaded.
    fresh()
    BACKEND.gate.clear()
    BACKEND.geometry_fails = True
    path, view, at_return = opens("widget.pdf", "a shift+click above")
    P.findui._FOCUS[("widget", WIN.id())] = 12345
    BACKEND.gate.set()
    wait_for(lambda: view.get_status("pdfpane_err") or OPENED, 10)
    BACKEND.geometry_fails = False
    P.findui._FOCUS.clear()
    check("row 6 a widget focused: kept, keyed, its line, nothing reopened",
          not view.closed and not OPENED
          and view.settings().get("pdf_pane_path") == path
          and "could not open" in view.get_status("pdfpane_err"),
          repr((OPENED, view.get_status("pdfpane_err"))))

    # Discovery answers none after the blank: given back; the report, the offer.
    fresh()
    saved = V._discovery_started, P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, None, True
    P._offered_disable = False
    try:
        path, view, at_return = opens("none found.pdf")
        V._discovered(None, "none here")
        sublime.drain()
        check("row 6 discovery answers none: given back; the report, the offer",
              OPENED == [path] and P._offered_disable
              and any("no PDF renderer" in m for m in STATUS), repr(OPENED))
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started, P._offered_disable = saved
    run_for(200)

    # K2, inside to_sublime: a marked tab is kept, whoever calls it.
    fresh()
    path = copy_of("marked.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    P.to_sublime(view, path)
    check("row 6 to_sublime on a marked tab: kept", not OPENED
          and not view.closed, repr(OPENED))


@row(7)
def _():
    # C1 h: the save net on an adopted tab, text-detected and hex-detected: a
    # no-edit ctrl+s writes nothing, a mark is dirty, and written once into a
    # PDF that stays a PDF; the name stays. And Sublime's own save of it, File >
    # Save. NO-SAVE on the real thing is the rig's. Revert: the clear out.
    for encoding in (WESTERN, HEX):
        fresh()
        path, view, at_return = opens("adopted %s.pdf" % encoding[:3],
                                      encoding=encoding)
        wait_for(lambda: loaded(view))
        run_for(1500)
        before = file_mark(path)
        viewer = V.for_view(view)
        ctrl_s(view)
        menu_save(view)
        run_for(2500)
        check("row 7 (h) %s: no mark: ctrl+s and File > Save leave the PDF"
              % encoding, read(path) == before[0] and view.file_name() == path,
              repr(view.file_name()))
        count = annots(path)
        mark(viewer)
        check("row 7 (h) %s: a mark reads dirty" % encoding, view.is_dirty())
        ctrl_s(view)
        run_for(2500)
        check("row 7 (h) %s: written once, a PDF, the name kept, clean"
              % encoding, annots(path) == count + 1 and is_pdf(path)
              and view.file_name() == path and not view.is_dirty(),
              repr((annots(path), view.is_dirty())))


@row(8)
def _():
    # C1 j: a marked tab stays dirty through its load, so nothing clears its
    # undo there. Revert: a clear in _loaded (the plant: a marked tab reads clean).
    fresh()
    path, before = written_once("marked restored.pdf")
    new_host()
    view = sublime_restored(path, marks=1, dirty=True)
    V.judge_all()
    rebuilt()
    wait_for(lambda: loaded(view))
    run_for(500)
    check("row 8 (j) a restored marked tab, loaded: dirty, its mark held",
          view.is_dirty() and unwritten(view) == 1,
          repr((view.is_dirty(), unwritten(view))))


@row(9)
def _():
    # N6: an edit typed in the byte view during the wait keeps it: that is what
    # _close_binary's dirty test is for (review of C1, F3). Revert: the test out.
    fresh()
    second = Win()
    path = copy_of("n6 typed.pdf")
    tab, viewer = open_tab(path, win=second)
    view = sublime_holds(path)
    L.on_load(view)
    view.buf.text, view.buf.modified = "his edit", True
    sublime.drain()
    run_for(200)
    check("row 9 N6, an edit in the wait: not closed, the edit there, unkeyed",
          not view.closed and view.buf.text == "his edit" and view.is_dirty()
          and not view.settings().get("pdf_pane_path"), repr(view.closed))
    sublime._windows.remove(second)
    second.views_[:] = []


def failing(view):
    """`view`, read, fails its adoption: _give_back's road, to its reopen."""
    BACKEND.geometry_fails = True
    L.on_load(view)
    wait_for(lambda: OPENED, 10)
    BACKEND.geometry_fails = False
    run_for(200)
    return [v for v in WIN.views_ if v.file_name() == view.file_name()
            and not v.closed][0]


def tab(name, group=0):
    view = View(Buf(os.path.join(folder(), name), "text\n"), WIN)
    view.group = group
    return view


@row(11)
def _():
    # C2 a: group and index kept. d: the focus on another tab stays, in its own
    # group or another. Beside another group's pair, a lone tab's give back
    # leaves that pair. Reverts: set_view_index out; the focus not put back;
    # select_sheets run for a lone tab. open_file's group is a wiring pin here:
    # the model's set_view_index moves the view whatever group it opened in.
    fresh()
    WIN.groups = 2
    tab("t0.txt")
    tab("t1.txt", group=1)
    view = sublime_holds(copy_of("place.pdf"))
    view.group = 1
    tab("t2.txt", group=1)
    select(WIN, view)
    WIN.active = view
    reopened = failing(view)
    check("row 11 (a) group and index kept", WIN.get_view_index(reopened) == (1, 1)
          and reopened.id() != view.id(), repr(WIN.get_view_index(reopened)))
    check("row 11 (a) the keyboard, on this tab, stays on it (not moved)",
          WIN.active == reopened, repr(WIN.active.id()))

    for label, group in (("in its group", 0), ("in another group", 1)):
        fresh()
        WIN.groups = 2
        other = tab("focus.txt", group=group)
        view = sublime_holds(copy_of("focus %d.pdf" % group))
        select(WIN, other)
        WIN.active = other
        reopened = failing(view)
        check("row 11 (d) the focus on another tab %s stays" % label,
              WIN.active == other, repr(WIN.active.id()))
        same_group = group == reopened.group
        check("row 11 (d) %s: the reopened view not side by side with it" % label,
              not same_group or selected(WIN).get(group) == [other.id()],
              repr(selected(WIN)))

    fresh()
    WIN.groups = 2
    view = sublime_holds(copy_of("beside a pair.pdf"))
    one = tab("one.txt", group=1)
    two = tab("two.txt", group=1)
    select(WIN, view)
    select(WIN, one, two)
    WIN.active = view
    reopened = failing(view)
    check("row 11 a lone tab beside another group's pair: the pair kept",
          selected(WIN) == {0: [reopened.id()], 1: sorted([one.id(), two.id()])},
          repr(selected(WIN)))


@row(12)
def _():
    # C2 b: a shift pair, the focus in group 2: both groups' selections kept
    # (W2). c: two given back in one tick (W12). Reverts: only this group's
    # selection read; the read after open_file (it has collapsed).
    fresh()
    WIN.groups = 2
    anchor = tab("anchor.txt")
    view = sublime_holds(copy_of("pair.pdf"))
    there = tab("there.txt", group=1)
    beside = tab("beside.txt", group=1)
    select(WIN, anchor, view)
    select(WIN, there, beside)          # a pair there too: a focus restores one
    WIN.active = there
    reopened = failing(view)
    check("row 12 (b) a pair, the focus in group 2: both groups' selections kept",
          selected(WIN) == {0: sorted([anchor.id(), reopened.id()]),
                            1: sorted([there.id(), beside.id()])}
          and WIN.active == there,
          repr((selected(WIN), WIN.active.id())))

    fresh()
    anchor = tab("anchor.txt")
    first = sublime_holds(copy_of("one.pdf"))
    second = sublime_holds(copy_of("two.pdf"))
    select(WIN, anchor, first, second)
    WIN.active = anchor
    P.to_sublime(first, first.file_name())
    P.to_sublime(second, second.file_name())
    names = sorted(os.path.basename(v.file_name())
                   for v in WIN.views_ if v.id() in selected(WIN).get(0, []))
    check("row 12 (c) two in one tick: the whole selection kept, the focus too",
          names == ["anchor.txt", "one.pdf", "two.pdf"] and WIN.active == anchor,
          repr((names, WIN.active.id())))
    run_for(200)


@row(13)
def _():
    # C2 e: a widget focused: kept, its line, no reopen; a panel merely visible,
    # the focus in the tab: given back (G-14). After C1's rig: on a plugin's
    # open_file Sublime has moved the keyboard, so F reads None and it reopens: a
    # typed key is in the byte view; its save is Sublime's own (X-SUBLIME-TEXTSAVE). Reverts:
    # the F test out; a visible panel counted.
    # (The take's new_file takes the keyboard, P-ACT: the widget is one he
    # went into while the new tab loaded.)
    fresh()
    view = sublime_holds(copy_of("widget.pdf"))
    path = view.file_name()
    BACKEND.gate.clear()
    BACKEND.geometry_fails = True
    L.on_load(view)
    P.findui._FOCUS[("widget", WIN.id())] = 12345
    BACKEND.gate.set()
    taken = tabs_of(path)
    view = taken[0] if taken else view
    wait_for(lambda: "could not open" in view.get_status("pdfpane_err") or OPENED,
             10)
    BACKEND.geometry_fails = False
    P.findui._FOCUS.clear()
    check("row 13 (e) a widget focused: kept, the line, no reopen", not OPENED
          and taken and not view.closed and view.settings().get("pdf_pane_path")
          and "could not open" in view.get_status("pdfpane_err"), repr(OPENED))

    fresh()
    WIN.other_panel = "console"
    view = sublime_holds(copy_of("visible panel.pdf"))
    reopened = failing(view)
    WIN.other_panel = None
    check("row 13 (e) a panel visible, the focus in the tab: given back",
          view.closed and OPENED and reopened.settings().get("pdf_pane_declined"))

    # The rig's route, c1-rw: an open with a panel focused: F reads the widget
    # before it and None after, since Sublime itself moves the keyboard to the
    # new tab; so by the failure there is no widget, and it reopens.
    fresh()
    path = copy_of("plugin open.pdf")
    original = read(path)
    P.findui._FOCUS[("widget", WIN.id())] = 12345
    before_open = P.findui.focused_widget(WIN)
    view = sublime_holds(path)
    WIN.active = view
    P.findui._FOCUS.clear()             # the open took the keyboard
    reopened = failing(view)
    check("row 13 c1-rw: F read a widget before the open and none after; "
          "reopened, the keyboard on it", before_open == 12345
          and P.findui.focused_widget(WIN) is None and WIN.active == reopened,
          repr(WIN.active.id()))
    reopened.buf.text, reopened.buf.modified = "q" + reopened.buf.text, True
    check("row 13 c1-rw: a typed key is in the byte view, dirty, the file "
          "unchanged (X-PLUGIN-OPEN)", reopened.is_dirty()
          and reopened.buf.text.startswith("q") and read(path) == original,
          repr(reopened.is_dirty()))


@row(14)
def _():
    # C2 f: the reader in window B: B in front (P18). g: no renderer: the offer
    # after the reopen, so the open does not dismiss it (W4). Reverts:
    # bring_to_front out; the offer before the give back.
    fresh()
    second = Win()
    view = sublime_holds(copy_of("reader.pdf"))
    WIN.active = view
    _bring_to_front(second)
    failing(view)
    check("row 14 (f) the reader in another window: that window in front",
          sublime.active_window() is second, repr(sublime.active_window().id()))
    _bring_to_front(WIN)
    sublime._windows.remove(second)
    second.views_[:] = []

    fresh()
    saved = V._discovery_started, P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, None, True
    P._offered_disable = False
    try:
        path, view, at_return = opens("no renderer offer.pdf")
        V._discovered(None, "none here")
        sublime.drain()
        check("row 14 (g) no renderer found after the blank: the offer stands, "
              "over the reopen", OPENED == [path] and WIN.quick_up
              and P._offered_disable, repr((OPENED, WIN.quick_up)))
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started, P._offered_disable = saved
    run_for(200)


@row(15)
def _():
    # C2 h: a shift+clicked failure, both directions (NO-FOCUS (a)): the pair
    # kept; below, the reopened view has the keyboard; above, the anchor keeps
    # it. `asked`: on the new view, whatever had it. Reverts: `asked` read for
    # nothing; was_multi out.
    for arm in ("a shift+click below", "a shift+click above"):
        fresh()
        BACKEND.geometry_fails = True
        path, view, at_return = opens("failed %s.pdf" % arm[-5:], arm)
        wait_for(lambda: OPENED, 10)
        BACKEND.geometry_fails = False
        run_for(200)
        reopened = [v for v in WIN.views_ if v.file_name() == path][0]
        anchor = [v for v in WIN.views_
                  if (v.file_name() or "").endswith("anchor.txt")][0]
        check("row 15 (h) %s: the pair kept" % arm,
              selected(WIN).get(0) == sorted([anchor.id(), reopened.id()]),
              repr(selected(WIN)))
        keyboard = reopened if arm.endswith("below") else anchor
        check("row 15 (h) %s: the keyboard on %s" % (
            arm, "the reopened view" if arm.endswith("below") else "the anchor"),
            WIN.active == keyboard, repr(WIN.active.id()))

    fresh()
    other = tab("other.txt")
    view = sublime_holds(copy_of("asked.pdf"))
    WIN.active = other
    P.to_sublime(view, view.file_name(), asked=True)
    run_for(200)
    reopened = [v for v in WIN.views_ if v.file_name().endswith("asked.pdf")][0]
    check("row 15 asked: the focus on the new view, as Sublime's open leaves it",
          WIN.active == reopened, repr(WIN.active.id()))


def entry(**args):
    """The menu or palette entry, as Sublime runs it."""
    P.PdfPaneOpenCommand(WIN).run(**args)


def plain(name, **kwargs):
    """A Sublime view of a copy of verify.pdf, as he has it: read, declined."""
    path = copy_of(name)
    view = sublime_holds(path, **kwargs)
    view.settings().set("pdf_pane_declined", True)
    return path, view


def tabs_of(path):
    return [v for v in WIN.views_ if v.valid and not v.closed
            and v.settings().get("pdf_pane_path") == path]


@row(21)
def _():
    # C3 a: a declined view + the entry, by files, by the tab menu, by the palette:
    # taken over (the take-over design 2.1, the entry): PdfPane's tab at the
    # view's place, the view closed, its pages. Revert: the branch removed (a
    # second tab beside the view).
    routes = (("the side bar's files", lambda path, view: entry(files=[path])),
              ("the tab menu", lambda path, view: entry(
                  group=view.group, index=WIN.get_view_index(view)[1])),
              ("the palette, the active view", lambda path, view: entry()))
    for label, act in routes:
        fresh()
        path, view = plain("adopt %s.pdf" % label[:7])
        WIN.active = view
        place = WIN.get_view_index(view)
        act(path, view)
        sublime.drain()
        tabs = tabs_of(path)
        new = tabs[0] if tabs else view
        ok = wait_for(lambda: loaded(new))
        run_for(500)
        check("row 21 (a) %s: taken: its tab at the view's place, keyed, the "
              "view closed, its pages" % label, ok and tabs_of(path) == [new]
              and new is not view and view.closed
              and WIN.get_view_index(new) == place and WIN.active is new
              and new.file_name() == path,
              repr((WINDOW_CALLS, place, WIN.get_view_index(new))))
        check("row 21 (a) %s: a new buffer: undo reaches no bytes, none "
              "replaced in the view" % label,
              not any("%PDF" in text for text in new.buf.undo)
              and view.id() not in REPLACED)


@row(22)
def _():
    # C3 b: a preview, auto-off, in a fresh session (backend and error None,
    # discovery not started): the same id, promoted (RT-23), adopted when
    # discovery answers. Then discovery finding none: the view back at its place,
    # the line, no second tab (RT2-1). Revert: `not no_renderer()` back to
    # `backend() is not None` (a second tab at the first use).
    def session():
        V._backend, V._backend_error, V._discovery_started = None, None, False
        V.discover_backend = lambda *a, **k: None

    def restore(saved, real):
        V._backend, V._backend_error, V._discovery_started = saved
        V.discover_backend = real

    fresh()
    saved, real = (BACKEND, None, V._discovery_started), V.discover_backend
    session()
    V.settings().set("auto_open_pdfs", False)
    try:
        path = copy_of("first use.pdf")
        view = sublime_holds(path)
        view.semi = True
        WIN.active = view
        entry(files=[path])
        sublime.drain()
        tabs = tabs_of(path)
        new = tabs[0] if tabs else view
        check("row 22 (b) not discovered yet: taken, a full tab, waiting",
              tabs == [new] and new is not view and view.closed
              and not new.semi and new.size() == 0
              and V.for_view(new) is None, repr(WINDOW_CALLS))
        V._discovered(BACKEND, None)
        sublime.drain()
    finally:
        V.settings().erase("auto_open_pdfs")
        restore(saved, real)
    check("row 22 (b) discovery answers: its pages in it",
          wait_for(lambda: loaded(new)) and tabs_of(path) == [new])
    run_for(500)

    fresh()
    saved, real = (BACKEND, None, V._discovery_started), V.discover_backend
    offered = P._offered_disable
    session()
    P._offered_disable = False
    V.settings().set("auto_open_pdfs", False)
    try:
        tab("left.txt")
        path = copy_of("first use none.pdf")
        view = sublime_holds(path)
        view.semi = True
        tab("right.txt")
        WIN.active = view
        entry(files=[path])
        sublime.drain()
        V._discovered(None, "none here")
        sublime.drain()
        run_for(200)
        reopened = [v for v in WIN.views_ if v.file_name() == path][0]
        check("row 22 (b) discovery finds none: back at its place, the line, no "
              "tab left, the offer", OPENED == [path]
              and WIN.get_view_index(reopened) == (0, 1)
              and not tabs_of(path)
              and reopened.settings().get("pdf_pane_declined")
              and any("no PDF renderer" in m for m in STATUS) and WIN.quick_up,
              repr((OPENED, WINDOW_CALLS)))
    finally:
        V.settings().erase("auto_open_pdfs")
        P._offered_disable = offered
        restore(saved, real)
    run_for(200)


@row(23)
def _():
    # C3 c: each plain_view test false: the view untouched, the entry opens as
    # today. Reverts: each test out (a dirty, loading or missing view blanked);
    # the name test out on an untitled tab (names_the_pdf(None, ...) raises).
    def as_today(label, path, view):
        text = view.buf.text
        check("row 23 (c) %s: plain_view says None" % label,
              V.plain_view(WIN, path) is None)
        entry(files=[path])
        sublime.drain()
        run_for(300)
        check("row 23 (c) %s: the view untouched" % label, view.buf.text == text
              and not view.settings().get("pdf_pane_path") and not view.closed,
              repr(len(view.buf.text)))

    fresh()
    path, view = plain("c dirty.pdf", dirty=True, text="his edit")
    as_today("dirty", path, view)
    wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]))
    check("row 23 (c) dirty: opened as today, a tab beside it",
          "new_file" in WINDOW_CALLS and len(tabs_of(path)) == 1)
    run_for(500)

    fresh()
    path, view = plain("c clone.pdf")
    other = clone(view)
    as_today("another view of the buffer", path, view)
    run_for(500)

    fresh()
    path, view = plain("c loading.pdf")
    view.buf.loading = True
    as_today("loading", path, view)
    view.buf.loading = False
    run_for(500)

    fresh()
    path, view = plain("c missing.pdf")
    os.remove(path)
    as_today("its file gone", path, view)
    check("row 23 (c) its file gone: today's line", any(
        "no such file" in m for m in STATUS), repr(STATUS[-1:]))

    fresh()
    saved = V._backend, V._backend_error, V._discovery_started
    V._backend, V._backend_error, V._discovery_started = None, "none here", True
    try:
        path, view = plain("c none.pdf")
        as_today("discovery answered none", path, view)
    finally:
        V._backend, V._backend_error, V._discovery_started = saved

    fresh()
    second = Win()
    path, view = plain("c elsewhere.pdf")
    keyed, viewer = open_tab(path, win=second)
    as_today("keyed in another window", path, view)
    sublime._windows.remove(second)
    second.views_[:] = []

    fresh()
    path = copy_of("c other name.txt")
    view = sublime_holds(path)
    check("row 23 (c) not .pdf: plain_view says None",
          V.plain_view(WIN, path) is None)

    fresh()
    untitled = View(Buf(None, "notes\n"), WIN)
    path, view = plain("c untitled beside.pdf")
    check("row 23 (c) an untitled tab in the window: no raise, the real one found",
          V.plain_view(WIN, path) == view)
    transient = sublime_holds(copy_of("c transient.pdf"))
    transient.transient = True
    check("row 23 (c) a transient preview is not offered up",
          V.plain_view(WIN, transient.file_name()) is None)
    untitled.valid = False


@row(24)
def _():
    # C3 d: a forward search's route and {path} on a declined view: as master, the
    # view untouched, a tab beside it. Reverts: `path` taken as the entry.
    for label, act in (("{path}", lambda path: entry(path=path)),
                       ("a page", lambda path: entry(files=[path], page=2)),
                       ("open_at, a forward search's", lambda path: P.open_at(
                           WIN, path))):
        fresh()
        path, view = plain("d %s.pdf" % label[:5])
        text = view.buf.text
        act(path)
        sublime.drain()
        wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]))
        run_for(300)
        check("row 24 (d) %s: the view untouched, declined; a tab beside it"
              % label, view.buf.text == text and not view.closed
              and view.settings().get("pdf_pane_declined")
              and "new_file" in WINDOW_CALLS and tabs_of(path) != [view],
              repr(WINDOW_CALLS))


@row(25)
def _():
    # C3 e: encrypted plain, the focus on the .tex: asked first. Cancel: the bytes
    # and the focus unchanged, "X needs a password". OK: adopted with the
    # password, focused. e2: the fall-through, Escape: the same line. Reverts:
    # unlock skipped (Escape leaves a blank tab where his bytes were); focus_view
    # before unlock (Escape leaves the keyboard on the bytes).
    def locked_plain(name):
        source = encrypted(name + " source.pdf")
        path = os.path.join(folder(), name + ".pdf")
        shutil.copy(source, path)
        tex = tab("main.tex")
        view = sublime_holds(path)
        view.settings().set("pdf_pane_declined", True)
        WIN.active = tex
        return path, view, tex

    fresh()
    path, view, tex = locked_plain("e cancel")
    text = view.buf.text
    entry(files=[path])
    check("row 25 (e) asked before anything: the prompt, the bytes there",
          wait_for(lambda: PANELS.up is not None, 10) and view.buf.text == text
          and not view.settings().get("pdf_pane_path"), repr(PANELS.shown))
    PANELS.cancel()
    sublime.drain()
    check("row 25 (e) Cancel: bytes and focus unchanged, the line, still declined",
          view.buf.text == text and WIN.active == tex
          and view.settings().get("pdf_pane_declined")
          and "PdfPane: e cancel.pdf needs a password" in STATUS,
          repr((WIN.active.id(), STATUS[-1:])))

    fresh()
    path, view, tex = locked_plain("e enter")
    entry(files=[path])
    wait_for(lambda: PANELS.up is not None, 10)
    PANELS.answer(PASSWORD)
    ok = wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]), 20)
    run_for(500)
    tabs = tabs_of(path)
    new = tabs[0] if tabs else view
    check("row 25 (e) OK: taken with the password, focused, the view closed",
          ok and tabs == [new] and new is not view and view.closed
          and WIN.active == new and V.for_view(new).password == PASSWORD,
          repr((WIN.active.id(), WINDOW_CALLS)))

    fresh()
    path, view, tex = locked_plain("e dirty")
    view.buf.text, view.buf.modified = "his edit", True
    entry(files=[path])
    wait_for(lambda: PANELS.up is not None, 10)
    PANELS.cancel()
    sublime.drain()
    check("row 25 (e2) the fall-through, Escape: the same line, his edit there",
          view.buf.text == "his edit"
          and "PdfPane: e dirty.pdf needs a password" in STATUS,
          repr(STATUS[-1:]))


@row(26)
def _():
    # C3 f: a failed adoption is 2.3: Sublime's view back, at its place, declined.
    # g: no view: _open_pdf as today; a failure there closes its own new tab. The
    # re-ask: a view gone plain-no-more during the probe opens as today. Reverts:
    # proceed not asking again.
    fresh()
    tab("left.txt")
    path, view = plain("f failed.pdf")
    tab("right.txt")
    WIN.active = view
    BACKEND.geometry_fails = True
    entry(files=[path])
    wait_for(lambda: OPENED, 10)
    BACKEND.geometry_fails = False
    run_for(200)
    reopened = [v for v in WIN.views_ if v.file_name() == path][0]
    check("row 26 (f) failed: Sublime's view back at its place, declined, the line",
          view.closed and WIN.get_view_index(reopened) == (0, 1)
          and reopened.settings().get("pdf_pane_declined")
          and any("could not open" in m for m in STATUS), repr(OPENED))

    fresh()
    path = copy_of("g no view.pdf")
    V.settings().set("auto_open_pdfs", False)   # row 1's Open is auto-off's (2.5)
    try:
        entry(files=[path])
        sublime.drain()
        ok = wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]))
    finally:
        V.settings().erase("auto_open_pdfs")
    run_for(500)
    check("row 26 (g) no view: a new tab, as today", ok and "new_file" in WINDOW_CALLS
          and not OPENED, repr(WINDOW_CALLS))

    # The view edited while the probe ran: proceed asks again, and opens as today.
    fresh()
    source = encrypted("g changed source.pdf")
    path = os.path.join(folder(), "g changed.pdf")
    shutil.copy(source, path)
    view = sublime_holds(path)
    entry(files=[path])
    wait_for(lambda: PANELS.up is not None, 10)
    view.buf.text, view.buf.modified = "typed meanwhile", True
    PANELS.answer(PASSWORD)
    wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]), 20)
    run_for(500)
    check("row 26 proceed asks again: an edit made in the prompt's wait is not "
          "blanked; a tab beside it", view.buf.text == "typed meanwhile"
          and not view.settings().get("pdf_pane_path") and len(tabs_of(path)) == 1,
          repr(len(view.buf.text)))


@row(27)
def _():
    # C3 h: the tab menu: hidden on a keyed unlocked tab, shown on a locked one, on
    # a plain one. Reverts: the gate out; the locked arm out.
    fresh()
    path = copy_of("h keyed.pdf")
    keyed, viewer = open_tab(path)
    index = WIN.get_view_index(keyed)[1]
    check("row 27 (h) a keyed, unlocked tab: hidden",
          not P.PdfPaneOpenCommand(WIN).is_visible(group=0, index=index))

    fresh()
    path, view = plain("h plain.pdf")
    index = WIN.get_view_index(view)[1]
    check("row 27 (h) a Sublime view: shown",
          P.PdfPaneOpenCommand(WIN).is_visible(group=0, index=index))

    fresh()
    source = encrypted("h locked source.pdf")
    path, view, at_return = opens("h locked.pdf", "a shift+click above",
                                  source=source)
    wait_for(lambda: view.id() in V._locked, 10)
    index = WIN.get_view_index(view)[1]
    check("row 27 (h) a locked tab: shown",
          P.PdfPaneOpenCommand(WIN).is_visible(group=0, index=index))
    check("row 27 (h) the palette and a side-bar PDF: as they were",
          P.PdfPaneOpenCommand(WIN).is_visible()
          and P.PdfPaneOpenCommand(WIN).is_visible(files=[path]))


@row(28)
def _():
    # 2.4, 2.5, NO-RCLICK (f): drop_preview_clones: a semi-transient, unkeyed view
    # of a clean buffer, while one not semi-transient stays, closes; the original
    # is adopted. A dirty buffer closes nothing; both semi-transient, nothing; a
    # Split View clone is a tab. Reverts: it out (no adoption); the dirty test out.
    fresh()
    path, view = plain("r preview clone.pdf")
    preview = clone(view)
    preview.semi = True
    entry(files=[path])
    sublime.drain()
    tabs = tabs_of(path)
    ok = tabs and wait_for(lambda: loaded(tabs[0]))
    run_for(500)
    check("row 28 a preview clone: closed, the original taken over",
          preview.closed and ok and view.closed and len(tabs_of(path)) == 1,
          repr((preview.closed, view.closed)))

    fresh()
    path, view = plain("r dirty.pdf", dirty=True, text="his edit")
    preview = clone(view)
    preview.semi = True
    V.drop_preview_clones(WIN, path)
    check("row 28 a dirty buffer: nothing closed", not preview.closed)

    fresh()
    path, view = plain("r both semi.pdf")
    view.semi = True
    preview = clone(view)
    preview.semi = True
    V.drop_preview_clones(WIN, path)
    check("row 28 both semi-transient: nothing closed (X-RCLICK-SEMI)",
          not preview.closed and not view.closed)

    fresh()
    path, view = plain("r split.pdf")
    split = clone(view)
    V.drop_preview_clones(WIN, path)
    check("row 28 a Split View clone: a tab, neither view closed",
          not split.closed and not view.closed)


@row(29)
def _():
    # The review of C3's 52: another plugin's scratch view named a .pdf, holding
    # typed text that is nowhere on disk: is_dirty() False, and not adoptable: the
    # entry leaves it. Revert: the scratch test out (the text gone).
    fresh()
    path, view = plain("scratch typed.pdf")
    view.buf.text = "typed in a scratch view, nowhere on disk"
    view.buf.scratch = True
    check("row 29 the plant: it reads clean", not view.is_dirty())
    entry(files=[path])
    sublime.drain()
    wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]))
    run_for(500)
    check("row 29 a scratch view with text: untouched, a tab beside it",
          view.buf.text.startswith("typed in a scratch view")
          and not view.settings().get("pdf_pane_path") and not view.closed
          and len(tabs_of(path)) == 1, repr(view.buf.text[:20]))


@row(30)
def _():
    # The review of C3's 56: drop_preview_clones closes only an unkeyed preview of
    # this PDF: a keyed semi-transient view stays, and another PDF's preview.
    # Reverts: its key test out; its name test out.
    fresh()
    path = copy_of("drop keyed.pdf")
    keyed, viewer = open_tab(path)
    keyed.semi = True
    other = clone(keyed)
    V.drop_preview_clones(WIN, path)
    run_for(100)
    check("row 30 a keyed semi-transient view: stays", not keyed.closed
          and V.for_view(keyed) is viewer and not other.closed,
          repr(keyed.closed))

    fresh()
    path, view = plain("drop this.pdf")
    preview = clone(view)
    preview.semi = True
    other_path, other = plain("drop another.pdf")
    other_preview = clone(other)
    other_preview.semi = True
    V.drop_preview_clones(WIN, path)
    check("row 30 this PDF's preview closed, another PDF's left", preview.closed
          and not other_preview.closed and not other.closed)


@row(31)
def _():
    # The review of C3's 55: typed or closed during the prompt: proceed asks again,
    # his view untouched, a tab of its own. Revert: proceed not asking again.
    for what in ("typed", "closed"):
        fresh()
        source = encrypted("prompt %s source.pdf" % what)
        path = os.path.join(folder(), "prompt %s.pdf" % what)
        shutil.copy(source, path)
        view = sublime_holds(path)
        entry(files=[path])
        wait_for(lambda: PANELS.up is not None, 10)
        if what == "typed":
            view.buf.text, view.buf.modified = "his edit", True
        else:
            view.close()
        PANELS.answer(PASSWORD)
        wait_for(lambda: [t for t in tabs_of(path) if loaded(t)], 20)
        run_for(500)
        tabs = tabs_of(path)
        check("row 31 %s in the prompt: his view untouched, a tab of its own" % what,
              len(tabs) == 1 and view not in tabs
              and (what != "typed" or view.buf.text == "his edit"),
              repr((len(tabs), view in tabs)))


def text_entry(**args):
    """*Open as Text*, as Sublime runs it."""
    P.PdfPaneOpenAsTextCommand(WIN).run(**args)


def side_bar(path):
    """(is *Open in PdfPane* shown, is *Open as Text* shown) on a side-bar right
    click on `path`, each judged as Sublime asks it."""
    return (P.PdfPaneOpenCommand(WIN).is_visible(files=[path]),
            P.PdfPaneOpenAsTextCommand(WIN).is_visible(files=[path]))


@contextlib.contextmanager
def auto(on):
    V.settings().set("auto_open_pdfs", on)
    try:
        yield
    finally:
        V.settings().erase("auto_open_pdfs")


def text_given_back(path):
    """What is left after *Open as Text*: Sublime's view of `path`, declined."""
    views = [v for v in WIN.views_ if v.valid and not v.closed
             and v.file_name() == path]
    return views[0] if len(views) == 1 \
        and views[0].settings().get("pdf_pane_declined") \
        and not views[0].settings().get("pdf_pane_path") else None


def locked_tab(name):
    """A PDF adopted and found locked, not in front: kept, its line up."""
    source = encrypted(name + " source.pdf")
    path, view, at_return = opens(name + ".pdf", "a shift+click above",
                                  source=source)
    wait_for(lambda: view.id() in V._locked, 10)
    run_for(200)
    return path, view


@row(33)
def _():
    # C4 a: each row of 2.5's table, auto-open on and off, as is_visible says it.
    # Reverts: each cell's. (open, text) on, then off.
    TABLE = (("1 no view", (False, True), (True, False)),
             ("1 one still loading", (False, True), (True, False)),
             ("2 a keyed view, alone", (False, True), (False, False)),
             ("2b locked", (True, True), (True, False)),
             ("3 a keyed view with a mark", (False, False), (False, False)),
             ("3 a keyed view with another view", (False, False), (False, False)),
             ("3 locked with another view", (True, False), (True, False)),
             ("4 a Sublime view, declined", (True, False), (True, False)),
             ("4 a Sublime view, dirty", (True, False), (True, False)))

    def state(label):
        if label == "1 no view":
            return copy_of("t none.pdf")
        if label == "1 one still loading":
            path = copy_of("t loading.pdf")
            view = sublime_holds(path)
            view.buf.loading = True
            return path
        if label.startswith("2 "):
            path = copy_of("t alone.pdf")
            open_tab(path)
            return path
        if label == "2b locked":
            return locked_tab("t locked")[0]
        if label.endswith("with a mark"):
            path = copy_of("t mark.pdf")
            view, viewer = open_tab(path)
            mark(viewer)
            return path
        if label.endswith("keyed view with another view"):
            path = copy_of("t clone.pdf")
            view, viewer = open_tab(path)
            clone(view)
            return path
        if label == "3 locked with another view":
            path, view = locked_tab("t locked clone")
            clone(view)
            return path
        if label.endswith("declined"):
            return plain("t declined.pdf")[0]
        return plain("t dirty.pdf", dirty=True, text="his edit")[0]

    for label, on_open, off_open in TABLE:
        fresh()
        path = state(label)
        with auto(True):
            got = side_bar(path)
        check("row 33 (a) %s, auto-open on: (open, text) %r" % (label, on_open),
              got == on_open, repr(got))
        with auto(False):
            got = side_bar(path)
        check("row 33 (a) %s, auto-open off: (open, text) %r" % (label, off_open),
              got == off_open, repr(got))
        for view in WIN.views_:
            view.buf.loading = False
        for view in list(V.VIEWERS.values()):
            view.pending[:] = []
        run_for(300)

    # What each does. Row 1, on: Sublime's view, declined; off: as today.
    fresh()
    path = copy_of("do none.pdf")
    text_entry(files=[path])
    run_for(200)
    back = text_given_back(path)
    check("row 33 (a) row 1, Open as Text: Sublime's view, declined, its first "
          "read left alone", back is not None and back.size() > 0 and not STARTS,
          repr(STARTS))
    fresh()
    path = copy_of("do off.pdf")
    with auto(False):
        entry(files=[path])
        sublime.drain()
        ok = wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]))
    run_for(500)
    check("row 33 (a) row 1, auto-off, Open: a tab, as today", ok
          and "new_file" in WINDOW_CALLS, repr(WINDOW_CALLS))
    fresh()
    path = copy_of("do on.pdf")
    entry(files=[path])
    sublime.drain()
    run_for(300)
    check("row 33 (a) row 1, auto-on, a stale Open: nothing done, it says why",
          not tabs_of(path) and "new_file" not in WINDOW_CALLS
          and any("do on.pdf" in m for m in STATUS), repr(STATUS[-1:]))


@row(34)
def _():
    # C4 b, W1: the right click's measured order: is_visible (row 1), then the
    # preview's on_load, adopted, then the pick: run reads row 2: back in the same
    # place, the focus on it, declined. Revert: `run` not judging again.
    fresh()
    tab("left.txt")
    path = copy_of("right click.pdf")
    check("row 34 (b) is_visible first: row 1, Open as Text",
          side_bar(path) == (False, True), repr(side_bar(path)))
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    buf.encoding_read, buf.hexadecimal = WESTERN, False
    view = View(buf, WIN)
    view.semi = True
    select(WIN, view)
    activate(view)
    tab("right.txt")
    WIN.active = view
    read_ends(view, as_text_form(read(path)))
    L.on_load(view)
    tabs = tabs_of(path)
    new = tabs[0] if tabs else view
    ok = wait_for(lambda: loaded(new))
    run_for(300)
    check("row 34 (b) on_load took it over, under the menu, at its place",
          ok and new is not view and view.closed
          and WIN.get_view_index(new) == (0, 1))
    text_entry(files=[path])
    run_for(200)
    back = text_given_back(path)
    check("row 34 (b) run reads row 2: closed, back in place, focused, declined",
          new.closed and back is not None and WIN.get_view_index(back) == (0, 1)
          and WIN.active == back and back.size() > 0,
          repr((new.closed, back is not None and WIN.get_view_index(back))))


@row(35)
def _():
    # C4 c, W16: a mixed selection: each entry acts on exactly its own, judged
    # again at the run. Revert: one action for all.
    fresh()
    nothing = copy_of("m none.pdf")
    adopted = copy_of("m tab.pdf")
    tab_view, viewer = open_tab(adopted)
    held = copy_of("m marked.pdf")
    held_view, held_viewer = open_tab(held)
    mark(held_viewer)
    declined, plain_view = plain("m declined.pdf")
    files = [nothing, adopted, held, declined, "/a/folder/notes.txt"]
    command = P.PdfPaneOpenCommand(WIN)
    check("row 35 (c) both entries shown", command.is_visible(files=files)
          and P.PdfPaneOpenAsTextCommand(WIN).is_visible(files=files))
    del OPENED[:]
    entry(files=files)
    sublime.drain()
    taken = tabs_of(declined)
    ok = taken and wait_for(lambda: loaded(taken[0]))
    run_for(500)
    check("row 35 (c) Open: only the Sublime view taken over", ok
          and len(taken) == 1 and plain_view.closed and not tabs_of(nothing)
          and V.for_view(tab_view) is viewer and not held_view.closed,
          repr(tabs_of(nothing)))
    text_entry(files=files)
    run_for(200)
    check("row 35 (c) Open as Text: row 1's and row 2's given back; the marked tab "
          "as it was, its Viewer and its mark",
          text_given_back(nothing) is not None and text_given_back(adopted) is not None
          and not held_view.closed and unwritten(held_view) == 1
          and V.for_view(held_view) is held_viewer, repr(OPENED))


@row(36)
def _():
    # C4 d: the trap: a marked tab offers nothing, and its run refuses too, by the
    # same judgement: to_sublime is never reached, and V._kept never closes its
    # Viewer. A stuck tab neither. Reverts: may_close out of the cell (with it out
    # of to_sublime: marks lost on a give back); run acting without the cell.
    fresh()
    path = copy_of("trap marked.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    called = []
    real = P.to_sublime
    P.to_sublime = lambda *a, **k: called.append(a) or real(*a, **k)
    try:
        check("row 36 (d) a marked tab: nothing shown", side_bar(path) == (False, False),
              repr(side_bar(path)))
        text_entry(files=[path])
        WIN.active = view
        text_entry()
        sublime.drain()
    finally:
        P.to_sublime = real
    check("row 36 (d) both runs refuse: no to_sublime, its Viewer and pages as they "
          "were, the mark held, no \"could not open\"", not called and not view.closed
          and V.for_view(view) is viewer and viewer.layout is not None
          and unwritten(view) == 1
          and not any("could not open" in m for m in STATUS),
          repr((called, STATUS[-2:])))
    check("row 36 (d) and it says why",
          any("trap marked.pdf" in m and "mark" in m for m in STATUS),
          repr(STATUS[-1:]))

    fresh()
    path = copy_of("trap stuck.pdf")
    view, viewer = open_tab(path)
    real_stuck = V.stuck
    V.stuck = lambda other: other.id() == view.id() or real_stuck(other)
    try:
        offered = side_bar(path)
        text_entry(files=[path])
        sublime.drain()
    finally:
        V.stuck = real_stuck
    check("row 36 (d) a stuck tab: nothing shown, its run refuses",
          offered == (False, False) and not view.closed, repr(offered))

    fresh()
    path = copy_of("trap clone.pdf")
    view, viewer = open_tab(path)
    other = clone(view)
    text_entry(files=[path])
    sublime.drain()
    check("row 36 (d) another view of it: its run refuses",
          not view.closed and not other.closed and V.for_view(view) is viewer)


@row(37)
def _():
    # C4 e: Open as Text leaves a view on which an undo reaches nothing: a new
    # buffer. A kept tab's bytes too: the way to them. Revert: `asked` off (the
    # focus goes back).
    fresh()
    other = tab("the tex.tex")
    path = copy_of("to text.pdf")
    view, viewer = open_tab(path)
    WIN.active = other
    text_entry(files=[path])
    run_for(200)
    back = text_given_back(path)
    check("row 37 (e) a new view, the bytes, nothing on its undo, clean", back is not
          None and back.id() != view.id() and back.size() > 0
          and back.buf.undo == [] and not back.is_dirty(), repr(back))
    check("row 37 (e) he asked: the focus on it", WIN.active == back,
          repr(WIN.active.id()))
    check("row 37 (e) the Viewer gone with its tab", V.for_view(view) is None)

    fresh()
    path, view = locked_tab("to text locked")
    text_entry(files=[path])
    run_for(200)
    back = text_given_back(path)
    check("row 37 a locked kept tab: to its bytes, declined", view.closed
          and back is not None and back.size() > 0, repr(view.closed))


@row(38)
def _():
    # C4 f, QF2, RT-9: row 2b: Open clears the decline and asks. Revert: row 2b
    # removed.
    fresh()
    path, view = locked_tab("two b")
    activate(view)
    ticks()
    wait_for(lambda: PANELS.up is not None, 10)
    PANELS.cancel()
    sublime.drain()
    run_for(300)
    check("row 38 (f) declined: Escape in front, no prompt", PANELS.up is None
          and P._declined == view.id(), repr(P._declined))
    check("row 38 (f) row 2b: both entries", side_bar(path) == (True, True),
          repr(side_bar(path)))
    entry(files=[path])
    sublime.drain()
    asked = wait_for(lambda: PANELS.up is not None, 10)
    check("row 38 (f) Open clears the decline and asks", asked
          and P._declined != view.id(), repr(P._declined))
    PANELS.cancel()
    sublime.drain()


@row(39)
def _():
    # C4 g: a run that finds nothing says why, never a silent click: each reason.
    # And the palette's call: always listed, acts on the active PDF tab, or says
    # why. Revert: the lines out.
    def says(label, words, act):
        del STATUS[:]
        act()
        sublime.drain()
        check("row 39 (g) %s: says why" % label, any(words in m for m in STATUS),
              repr(STATUS[-1:]))

    fresh()
    path = copy_of("why open.pdf")
    tab_view, viewer = open_tab(path)
    says("Open on a tab that is open", "has its PdfPane tab already",
         lambda: entry(files=[path]))
    fresh()
    path, view = plain("why text.pdf")
    says("Open as Text on Sublime's view", "in Sublime's own view already",
         lambda: text_entry(files=[path]))
    fresh()
    path = copy_of("why off.pdf")
    tab_view, viewer = open_tab(path)
    with auto(False):
        says("Open as Text, auto-off, row 2's", "auto-open is off",
             lambda: text_entry(files=[path]))
    fresh()
    path = copy_of("why off none.pdf")
    with auto(False):
        says("Open as Text, auto-off, row 1's", "auto-open is off",
             lambda: text_entry(files=[path]))

    # The palette's: listed always; what it acts on is the tab in front.
    fresh()
    command = P.PdfPaneOpenAsTextCommand(WIN)
    check("row 39 the palette's: always listed", command.is_visible())
    other = tab("no pdf.txt")
    WIN.active = other
    says("the palette, no PDF in front", "needs a PDF", lambda: text_entry())
    fresh()
    path = copy_of("palette keyed.pdf")
    view, viewer = open_tab(path)
    WIN.active = view
    with auto(False):
        text_entry()
    run_for(200)
    check("row 39 the palette acts on the PDF tab in front, auto-off too",
          view.closed and text_given_back(path) is not None, repr(view.closed))
    fresh()
    path, view = plain("palette plain.pdf")
    WIN.active = view
    says("the palette on Sublime's view", "in Sublime's own view already",
         lambda: text_entry())


@row(40)
def _():
    # C4 h: NO-RCLICK (f): the focus in group 1, the PDF in group 2, a right click:
    # a clone first, semi-transient, unkeyed, no on_load, activated, then
    # is_visible. Keyed: row 2; run closes the preview, acts on the original, in
    # its group, with the focus. Declined: row 4. A dirty buffer closes nothing. A
    # Split View clone stays row 3. Reverts: a preview clone counted as another
    # view (row 3: the entry gone in his layout); the previews not closed.
    def preview_of(view):
        preview = clone(view)
        preview.semi, preview.group = True, 0
        WIN.active = preview
        return preview

    fresh()
    WIN.groups = 2
    tab("main.tex")
    path = copy_of("r keyed.pdf")
    view, viewer = open_tab(path)
    view.group = 1
    preview = preview_of(view)
    check("row 40 (h) keyed + a preview clone: row 2", side_bar(path) == (False, True),
          repr(side_bar(path)))
    text_entry(files=[path])
    run_for(200)
    back = text_given_back(path)
    check("row 40 (h) run: the preview closed, the original given back, in its "
          "group, focused", preview.closed and view.closed and back is not None
          and back.group == 1 and WIN.active == back,
          repr((preview.closed, view.closed)))

    fresh()
    WIN.groups = 2
    tab("main.tex")
    path, view = plain("r declined.pdf")
    view.group = 1
    preview = preview_of(view)
    check("row 40 (h) declined + a preview clone: row 4", side_bar(path) == (True, False),
          repr(side_bar(path)))
    entry(files=[path])
    sublime.drain()
    taken = tabs_of(path)
    ok = taken and wait_for(lambda: loaded(taken[0]))
    run_for(300)
    check("row 40 (h) Open: the preview closed, the original taken over in "
          "its group", ok and preview.closed and view.closed
          and len(taken) == 1 and taken[0].group == 1,
          repr((preview.closed, view.closed)))

    fresh()
    WIN.groups = 2
    path = copy_of("r dirty.pdf")
    view, viewer = open_tab(path)
    view.group = 1
    mark(viewer)
    preview = preview_of(view)
    text_entry(files=[path])
    sublime.drain()
    check("row 40 (h) a dirty buffer: nothing closed, nothing given back",
          not preview.closed and not view.closed and unwritten(view) == 1)

    fresh()
    path = copy_of("r split.pdf")
    view, viewer = open_tab(path)
    split = clone(view)
    check("row 40 (h) a Split View clone stays row 3", side_bar(path) == (False, False),
          repr(side_bar(path)))
    run_for(100)

    # Both semi-transient (auto-off's preview in group 2): nothing discounted.
    fresh()
    path = copy_of("r both semi.pdf")
    view, viewer = open_tab(path)
    view.semi = True
    preview = clone(view)
    preview.semi = True
    check("row 40 (h) both semi-transient: another view, row 3 (X-RCLICK-SEMI)",
          side_bar(path) == (False, False), repr(side_bar(path)))

    # A PDF open only in another window is "no view" here (C0-7, P9): Open as Text
    # in window B opens here, and A's tab stays. Off, row 1 reads Open here.
    fresh()
    second = Win()
    path = copy_of("r other window.pdf")
    tab_there, viewer = open_tab(path, win=second)
    _bring_to_front(WIN)
    check("row 40 open only in another window: row 1 here",
          side_bar(path) == (False, True), repr(side_bar(path)))
    with auto(False):
        check("row 40 and auto-off: row 1 here, Open", side_bar(path) == (True, False),
              repr(side_bar(path)))
    text_entry(files=[path])
    run_for(200)
    here = [v for v in WIN.views_ if v.file_name() == path and not v.closed]
    check("row 40 Open as Text in this window: a view here, declined; that window's "
          "tab open, its Viewer alive", not tab_there.closed
          and V.for_view(tab_there) is viewer and len(here) == 1
          and here[0].settings().get("pdf_pane_declined"),
          repr((tab_there.closed, here)))
    sublime._windows.remove(second)
    second.views_[:] = []


@row(41)
def _():
    # The review of C4's 61, 2.5 row 3: a locked tab with a mark offers Open in
    # PdfPane, on and off; Open as Text stays refused. Revert: marked judged before
    # locked.
    fresh()
    path = encrypted("locked marked.pdf")
    view = restored(path, 1, clean=False)
    WIN.active = tab("other.txt")
    rebuilt()
    wait_for(lambda: view.id() in V._locked, 20)
    run_for(200)
    check("row 41 the plant: locked, with a mark, no Viewer",
          P._locked_now(view) and unwritten(view) == 1)
    with auto(True):
        on = side_bar(path)
    with auto(False):
        off = side_bar(path)
    check("row 41 locked with a mark: Open shown, Open as Text not, on and off",
          on == (True, False) and off == (True, False), repr((on, off)))


@row(42)
def _():
    # The review of C4's 63, F1: a stale pick, each reason, each entry, each
    # setting: its line, whole, and true for the entry picked. Reverts: each line
    # out; the row asked without the entry.
    STALE = (
        ("no view", True, "open", "%s is not open -- Sublime opens it, and PdfPane "
         "takes it from there"),
        ("no view", False, "text", "auto-open is off, so %s opens as Sublime opens it"),
        ("keyed", True, "open", "%s has its PdfPane tab already"),
        ("keyed", False, "open", "%s has its PdfPane tab already"),
        ("keyed", False, "text", "auto-open is off, and %s has its PdfPane tab -- "
         "PdfPane: Open as Text gives it back"),
        ("locked", False, "text", "auto-open is off, and %s has its PdfPane tab -- "
         "PdfPane: Open as Text gives it back"),
        ("marked", True, "open", "%s has its PdfPane tab already"),
        ("marked", True, "text", "%s has a mark not yet written -- save it or undo "
         "it first"),
        ("shared", True, "open", "%s has its PdfPane tab already"),
        ("shared", True, "text", "%s has another view open -- close that first"),
        ("locked shared", True, "text", "%s has another view open -- close that "
         "first"),
        ("sublime", True, "text", "%s is in Sublime's own view already"),
        ("stuck", True, "open", "%s has a save that cannot finish -- see its tab"),
        ("stuck", True, "text", "%s has a save that cannot finish -- see its tab"),
    )

    def state(kind):
        if kind == "no view":
            return copy_of("w none.pdf")
        if kind in ("keyed", "marked", "shared", "stuck"):
            path = copy_of("w %s.pdf" % kind)
            view, viewer = open_tab(path)
            if kind == "marked":
                mark(viewer)
            elif kind == "shared":
                clone(view)
            elif kind == "stuck":
                V.stuck = lambda other: other.id() == view.id() or REAL_STUCK(other)
            return path
        if kind == "locked":
            return locked_tab("w locked")[0]
        if kind == "locked shared":
            path, view = locked_tab("w locked shared")
            clone(view)
            return path
        return plain("w sublime.pdf")[0]

    REAL_STUCK = V.stuck
    for kind, on, picked, line in STALE:
        fresh()
        path = state(kind)
        act = entry if picked == "open" else text_entry
        with auto(on):
            offered = side_bar(path)[0 if picked == "open" else 1]
            del STATUS[:]
            act(files=[path])
            sublime.drain()
        V.stuck = REAL_STUCK
        want = "PdfPane: " + line % os.path.basename(path)
        check("row 42 %s, auto-open %s, a stale %s: not offered, and says so"
              % (kind, "on" if on else "off", picked),
              not offered and STATUS[-1:] == [want], repr(STATUS[-1:]))
        run_for(100)


@row(43)
def _():
    # The review of C4's 64: a plugin's files= with a page opens and turns, as the
    # docstring says: the table is the menu's, and a menu passes no page. Revert:
    # the filter read for a page too.
    fresh()
    path = copy_of("files and page.pdf")
    turned = []
    real_goto = V.Place.goto

    def noted_goto(self, page, *args, **kwargs):
        turned.append(page)
        return real_goto(self, page, *args, **kwargs)
    V.Place.goto = noted_goto
    try:
        entry(files=[path], page=2)
        sublime.drain()
        ok = wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]))
        run_for(500)
    finally:
        V.Place.goto = real_goto
    check("row 43 files= and a page, no view, auto-on: a tab, turned to that page",
          ok and 2 in turned, repr((tabs_of(path), turned)))


def goto_preview(name, source=FIXTURE):
    """A row Goto Anything rests on (NO-GOTO): a new transient view, its
    buffer's on_new_buffer (P-NB) and tick (index -1, R3), no activation;
    its read still going. (path, view)."""
    path = copy_of(name, source)
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    buf.encoding_read, buf.hexadecimal = WESTERN, False
    view = View(buf, WIN)
    view.transient = True
    born(view)
    sublime.drain()                     # the tick
    return path, view


def goto_read(view):
    """Its read ends: the bytes in, its first read's on_load."""
    if view.valid and not view.closed:
        read_ends(view, as_text_form(read(view.file_name())))
        L.on_load(view)
    sublime.drain()


def goto_row(name, source=FIXTURE):
    """A row Goto Anything rests on, read: goto_preview, then goto_read."""
    path, view = goto_preview(name, source)
    goto_read(view)
    return path, view


def goto_leaves(view):
    """The overlay moves on, or Escape: its preview goes, no tab left."""
    WIN.views_.remove(view)
    view.buf.views.remove(view)
    view.valid = False


def goto_enter(view):
    """Enter (NO-GOTO): the same view, promoted, the overlay's widget deactivated,
    then on_activated about 7 ms later."""
    view.transient = False
    L.on_deactivated(GOTO_WIDGET[0])
    run_for(7)
    activate(view)


def goto_up():
    GOTO_WIDGET[0] = FakeWidget(WIN, "goto_anything:input")
    L.on_activated(GOTO_WIDGET[0])


GOTO_WIDGET = [None]


@row(51)
def _():
    # C5 a: each row a transient on_load, untouched, unpromoted, with no Viewer;
    # the overlay stays; Escape: all gone, no tab left, nothing asked of a backend.
    # Revert: N4 out (the blank promotes it, and the overlay closes at the first
    # row).
    fresh()
    goto_up()
    rows = [goto_row("preview %d.pdf" % number) for number in range(3)]
    for path, view in rows:
        check("row 51 (a) %s: untouched: its bytes, transient, unkeyed, marked"
              % os.path.basename(path), view.transient and view.size() > 0
              and not view.settings().get("pdf_pane_path")
              and view.settings().get("pdf_pane_previewed") and not CALLS,
              repr(CALLS[:2]))
    run_for(300)
    check("row 51 (a) no Viewer, no new tab", not STARTS
          and "new_file" not in WINDOW_CALLS and not OPENED, repr(STARTS))
    for path, view in rows:
        goto_leaves(view)
    L.on_deactivated(GOTO_WIDGET[0])
    run_for(300)
    check("row 51 (a) Escape: nothing left, and no event made one",
          not [v for v in WIN.views_ if v.valid] and not STARTS, repr(STARTS))
    # N4 is asked first: a declined transient, and with auto-open off, the same.
    fresh()
    with auto(False):
        path, view = goto_row("preview off.pdf")
    check("row 51 (a) auto-off: marked too, untouched",
          view.settings().get("pdf_pane_previewed") and view.size() > 0)
    goto_leaves(view)


@row(52)
def _():
    # C5 b: Enter: the same view id, promoted, then its activation: taken over
    # (the take-over 2.1 (3)), its pages in PdfPane's tab. The others gone. Reverts: the activation's site
    # out (bytes stay); its transient test out (the mark spent while a preview).
    fresh()
    goto_up()
    first_path, first = goto_row("rest one.pdf")
    path, view = goto_row("rest two.pdf")
    goto_leaves(first)
    activate(view)                      # a transient's own activation, if any
    run_for(100)
    check("row 52 (b) activated while still transient: nothing, the mark kept",
          view.transient and view.size() > 0
          and view.settings().get("pdf_pane_previewed")
          and not view.settings().get("pdf_pane_path"), repr(view.size()))
    goto_enter(view)
    tabs = tabs_of(path)
    new = tabs[0] if tabs else view
    at_return = (new.settings().get("pdf_pane_path"), new.size())
    ok = wait_for(lambda: loaded(new))
    run_for(500)
    check("row 52 (b) Enter: taken over at the activation, its tab empty there",
          at_return == (path, 0) and new is not view and view.closed and ok,
          repr(at_return))
    check("row 52 (b) its pages, one Viewer, on the new tab",
          STARTS == [new.id()] and len(tabs) == 1
          and not first.settings().get("pdf_pane_path"), repr(STARTS))
    activate(new)
    run_for(100)
    check("row 52 (b) a later look: nothing more", STARTS == [new.id()],
          repr(STARTS))


@row(53)
def _():
    # 2.7: Enter where N2-N7 say Sublime keeps it: nothing, the setting erased, so
    # Enter never leaves it marked: auto-open off; dirty; a tab of it elsewhere; no
    # renderer. Reverts: the setting not erased (a later look adopts it);
    # the guards bypassed at the activation (auto-off adopted).
    def sublime_keeps(label, view):
        text = view.buf.text
        view.transient = False
        activate(view)
        sublime.drain()
        run_for(100)
        check("row 53 %s: Enter leaves it Sublime's, the setting erased" % label,
              view.buf.text == text and not view.settings().get("pdf_pane_path")
              and not view.settings().get("pdf_pane_previewed"),
              repr(view.settings().get("pdf_pane_path")))

    fresh()
    with auto(False):
        path, view = goto_row("enter off.pdf")
        sublime_keeps("auto-open off", view)
        activate(view)
        run_for(100)
        check("row 53 auto-off: a later look: still Sublime's",
              not view.settings().get("pdf_pane_path"))
    run_for(100)
    activate(view)
    run_for(100)
    check("row 53 auto-on since: the setting is gone, so a look does not adopt it",
          not view.settings().get("pdf_pane_path"))

    fresh()
    path, view = goto_row("enter dirty.pdf")
    view.buf.text, view.buf.modified = "his edit", True
    sublime_keeps("dirty", view)

    fresh()
    saved = V._backend, V._backend_error, V._discovery_started, P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, "none here", True
    P._offered_disable = False
    try:
        path, view = goto_row("enter none.pdf")
        sublime_keeps("no renderer", view)
    finally:
        V._backend, V._backend_error, V._discovery_started, \
            P._offered_disable = saved

    # A tab of it in another window: that tab answers, and this view goes (N6).
    fresh()
    second = Win()
    _bring_to_front(WIN)
    path = copy_of("enter elsewhere.pdf")
    keyed, viewer = open_tab(path, win=second)
    _bring_to_front(WIN)
    other_path, view = goto_row("enter elsewhere preview.pdf")
    view.buf.name = path
    view.transient = False
    activate(view)
    sublime.drain()
    run_for(200)
    check("row 53 N6 a tab elsewhere: it answers, this view goes", view.closed
          and V.for_view(keyed) is viewer, repr(view.closed))
    _bring_to_front(WIN)
    sublime._windows.remove(second)
    second.views_[:] = []


@row(54)
def _():
    # C5 c: an old byte tab's activation does nothing: only a preview that was
    # marked by its on_load. A click into a tab restored unkeyed, a side-bar preview
    # already read. Revert: the pdf_pane_previewed test removed (every old byte tab
    # adopted at a click).
    fresh()
    view = sublime_holds(copy_of("old tab.pdf"))
    text = view.buf.text
    activate(view)
    run_for(200)
    check("row 54 (c) a restored unkeyed tab: untouched at its activation",
          view.buf.text == text and not view.settings().get("pdf_pane_path")
          and not STARTS, repr(STARTS))
    preview = sublime_holds(copy_of("old preview.pdf"))
    preview.semi = True
    text = preview.buf.text
    activate(preview)
    run_for(200)
    check("row 54 (c) a semi-transient view, no mark: untouched",
          preview.buf.text == text and not preview.settings().get("pdf_pane_path"))
    txt = View(Buf(os.path.join(folder(), "notes.txt"), "text\n", scratch=False), WIN)
    txt.transient = True
    L.on_load(txt)
    check("row 54 another name, transient: no mark",
          not txt.settings().get("pdf_pane_previewed"))
    txt.transient = False
    activate(txt)


@row(55)
def _():
    # A reload crosses the setting (P4; 2.8): a preview marked by the generation
    # before, Enter on this one: taken over. Revert: the mark in module state.
    fresh()
    goto_up()
    path, view = goto_row("rest reload.pdf")
    reloaded(55, "vouched", "314")
    goto_enter(view)
    tabs = tabs_of(path)
    ok = tabs and wait_for(lambda: loaded(tabs[0]))
    run_for(500)
    check("row 55 marked before a reload, Enter after it: taken over",
          ok and view.closed and len(tabs) == 1, repr(ok))


@row(56)
def _():
    # The review of C5's 71: a locked tab with a mark and no other view: Open as
    # Text's stale pick and the palette's say why, truly: no "another view". Revert:
    # its row read as "locked, shared".
    fresh()
    path = encrypted("locked marked line.pdf")
    view = restored(path, 1, clean=False)
    WIN.active = tab("other.txt")
    rebuilt()
    wait_for(lambda: view.id() in V._locked, 20)
    run_for(200)
    want = ("PdfPane: locked marked line.pdf needs its password before its mark can "
            "be written -- PdfPane: Reload asks for it")
    check("row 56 its own row, Open shown", P.side_bar_row(WIN, path)
          == "locked, marked" and side_bar(path) == (True, False), repr(side_bar(path)))
    del STATUS[:]
    text_entry(files=[path])
    check("row 56 the side bar's stale pick: the true line", STATUS[-1:] == [want],
          repr(STATUS[-1:]))
    WIN.active = view
    del STATUS[:]
    text_entry()
    sublime.drain()
    check("row 56 the palette's: the true line, the tab and its mark kept",
          STATUS[-1:] == [want] and not view.closed and unwritten(view) == 1,
          repr(STATUS[-1:]))
    PANELS.up and PANELS.cancel()


@row(57)
def _():
    # The review of C5's 73: the file deleted between the row and Enter: the preview
    # stays Sublime's, its text there, the mark gone. Revert: isfile out (the last
    # copy blanked).
    fresh()
    path, view = goto_row("gone at enter.pdf")
    os.remove(path)
    view.transient = False
    text = view.buf.text
    activate(view)
    run_for(200)
    check("row 57 its file gone at Enter: its text kept, unkeyed, the mark gone",
          view.buf.text == text and not view.settings().get("pdf_pane_path")
          and not view.settings().get("pdf_pane_previewed") and not CALLS,
          repr(view.settings().get("pdf_pane_path")))


# ------------------------------------------------------------- C6: clones
# The model as measured (design 2.6, v4.0): phantoms are the buffer's, so a
# clone shows the tab's pages (savenet's BufferPhantoms); Split View copies
# none of PdfPane's view settings (savenet's clone(): fresh settings); a
# view's settings read his Preferences where it sets none (ViewSettings);
# a view's rows are its own (View.text_to_layout, `taller`).


def in_clone(viewer, other, page, x, y):
    """Where the reader presses in `other` for the tab-layout point (x, y)
    on `page`: the same place in the page's image, which ends where the
    next line starts in each view. (x, y) for the event."""
    n = viewer.n_pages()
    if page + 1 < n:
        end_tab = viewer.layout.offsets()[page + 1]
        end_here = other.text_to_layout(page + 1)[1]
    else:
        end_tab = viewer.layout.total_height()
        end_here = other.layout_extent()[1]
    return x, end_here - (end_tab - y) - other.y


def cloned(name="clone.pdf", marks=0, source=FIXTURE):
    """A loaded PdfPane tab and its Split View clone, read at a poll. Split
    View's own events reach the clone: its activation, then on_clone
    (rigcheck-1017)."""
    path = copy_of(name, source)
    view, viewer = open_tab(path)
    for _ in range(marks):
        mark(viewer)
    other = clone(view)
    L.on_activated(other)
    L.on_clone(other)
    WIN.focus_view(view)
    run_for(500)                        # the poll
    return path, view, viewer, other


def own_settings(view):
    return {key for key in view.settings()}


@row(61)
def _():
    # C6 a, c: one set of pages, the tab's, shown in the clone; the clone gets
    # its menu at the poll and nothing else: no Viewer, no key, no pdf_pane, no
    # scratch, no buffer edit, the tab dirty over its mark. A mark from the
    # clone at a word marks that word. Revert: a second set on the clone (the
    # extent doubles, a mark off by rows).
    expected_mark(1)
    fresh()
    path, view, viewer, other = cloned("c6 one set.pdf", marks=1)
    n = viewer.n_pages()
    sets = [s for s in view.buf.phantom_sets if s.key == "pdfpane" and s.phantoms]
    check("row 61 (a) one set: the buffer's pages laid once, the tab's",
          len(shown(view.buf)) == one_set(viewer) and sets == [viewer.ps],
          "laid=%d sets=%d" % (len(shown(view.buf)), len(sets)))
    # F-DRESS: the clone wears the tab's furniture, the whole menu among it,
    # the keys' context and its own page and resume point (the restart spot:
    # each view's own, written at its rest); nothing else: no key, no
    # scratch (Y on Windows).
    check("row 61 (c) the clone: the tab's furniture, the keys' context, its "
          "own page and resume point, nothing else",
          other.settings().get("context_menu")
          == V.VIEW_SETTINGS["context_menu"]
          and own_settings(other) - {"atomic_save"}
          == set(V.VIEW_SETTINGS) | {"pdf_pane_view", "pdf_pane_page",
                                     "pdf_pane_anchor"},
          repr(sorted(own_settings(other))))
    check("row 61 (c) master's unkeyed clone: no Viewer, no key, the buffer as it "
          "was, the tab dirty over its mark", V.for_view(other) is None
          and not other.settings().get("pdf_pane_path")
          and other.commands == [] and view.is_dirty() and unwritten(view) == 1,
          repr((V.for_view(other), other.commands)))
    before = list(viewer.pending)
    x, y = as_seen(viewer, 1, *word_point(viewer, 1))
    P.PdfPaneHighlightHereCommand(other).run(None, {"x": x, "y": y - other.y})
    wait_for(lambda: len(viewer.pending) > len(before), 30)
    run_for(200)
    # By mark id: the pending list is derived afresh (the better undo).
    known = {m.mid for m in before}
    made = [m.annot for m in viewer.pending if m.mid not in known]
    got = (made[0].page, [tuple(r) for r in made[0].rects]) if made else None
    check("row 61 (e) a press in the clone marks that word, in the tab's list, "
          "both views dirty", got == expected_mark(1) and view.is_dirty()
          and other.is_dirty(), repr((got, expected_mark(1))))


@row(62)
def _():
    # C6 b: the render window takes the clone's range, its on-screen pages
    # before the tab's prefetch (attack v4, F3); eviction keeps both ranges;
    # `visible` and the status still the tab's. Reverts: one range; the union
    # out; the priority by the tab's range alone; `visible` widened.
    path, view, viewer, other = cloned("c6 ranges.pdf")
    far = viewer.n_pages() - 1
    other.y = viewer.layout.offsets()[far]
    viewer.sync_wanted()
    with viewer.cond:
        wanted = list(viewer.wanted)
    tab = viewer.tab_place
    after_tab = tab.visible[1] + 1
    check("row 62 (b) the clone's pages wanted, before the tab's prefetch",
          far in wanted and after_tab in wanted
          and wanted.index(far) < wanted.index(after_tab),
          repr(wanted[:8]))
    check("row 62 (b) `visible` and the page the status names: the tab's",
          tab.visible[0] == 0 and tab.visible[1] < far
          and tab.current_page() == 0,
          repr((tab.visible, tab.current_page())))
    import types
    state = types.SimpleNamespace(
        wanted=wanted, cache={}, failed=set(), inflight=set(), cap=len(wanted),
        _ranges=[tab.visible, viewer.place(other).visible], reads_open=True,
        n_pages=viewer.n_pages, budget=None)
    batch = V.Viewer._next_batch(state)
    check("row 62 (b) the first batch: the pages on screen in either view alone",
          batch == sorted(set(range(tab.visible[0], tab.visible[1] + 1))
                          | {far}), repr(batch))
    wait_for(lambda: far in viewer.cache and 0 in viewer.cache, 30)
    real = V._int_setting
    V._int_setting = lambda key, default=None: 0 if key == "cache_budget_mb" \
        else real(key, default)
    V.forget_tick_settings()    # read through the stand-in (C1's cache)
    try:
        viewer.evict()
    finally:
        V._int_setting = real
        V.forget_tick_settings()
    check("row 62 (b) budget 0: both views' pages kept",
          far in viewer.cache and 0 in viewer.cache, repr(sorted(viewer.cache)))


@row(63)
def _():
    # C6b (2.6a, reversing C6 d): the clone's menu is the tab's whole menu;
    # Discard drops the buffer's marks from the clone, as Revert in a text
    # clone reverts the buffer (call 34); Back and Contents act there; a
    # clone of a tab not loaded, or locked, offers nothing (attack v4, F6).
    # Reverts: the resolution out of PdfPaneBase (nothing offered in the
    # clone); the clone's own menu again.
    path, view, viewer, other = cloned("c6 menu.pdf", marks=1)
    check("row 63 (2.6a) the clone's menu: the tab's whole menu",
          other.settings().get("context_menu")
          == V.VIEW_SETTINGS["context_menu"],
          repr(other.settings().get("context_menu")))
    check("row 63 (2.6a) Discard, Contents offered in the clone",
          P.PdfPaneDropPendingCommand(other).is_visible()
          and P.PdfPaneOutlineCommand(other).is_enabled())
    real = sublime.ok_cancel_dialog
    sublime.ok_cancel_dialog = lambda *args: True
    try:
        P.PdfPaneDropPendingCommand(other).run(None)
    finally:
        sublime.ok_cancel_dialog = real
    check("row 63 (2.6a, call 34) and Discard there drops the buffer's mark",
          unwritten(view) == 0 and not viewer.pending, repr(unwritten(view)))

    fresh()
    built = os.path.join(REPO, "tests", "fixtures", "synctex", "main.pdf")
    path, view, viewer, other = cloned("c6 source.pdf", source=built)
    shutil.copy(built[:-4] + ".synctex.gz", path[:-4] + ".synctex.gz")
    viewer.find_sidecar()
    x, y = word_point(viewer, 0)
    check("row 63 (d) a LaTeX build: Open the source offered over a line in "
          "the clone", viewer.sync_usable()
          and P.PdfPaneSourceHereCommand(other).is_visible(
              {"x": x, "y": y - other.y}), repr(viewer.sync_usable()))

    fresh()
    BACKEND.gate.clear()                # the tab's geometry still to come
    try:
        path, view, at_return = opens("c6 loading.pdf")
        sublime.drain()
        other = clone(view)
        check("row 63 (d) a clone of a tab still loading: nothing offered",
              V.for_view(view) is not None
              and not P.PdfPaneCopyCommand(other).is_visible("page")
              and not P.PdfPaneHighlightHereCommand(other).is_visible(
                  {"x": 1, "y": 1}))
    finally:
        BACKEND.gate.set()
    wait_for(lambda: loaded(view))
    run_for(300)

    fresh()
    source = encrypted("c6 locked source.pdf")
    path, view, at_return = opens("c6 locked.pdf", "a shift+click above",
                                  source=source)
    wait_for(lambda: view.id() in V._locked, 10)
    other = clone(view)
    check("row 63 (d) a clone of a locked tab: nothing offered",
          not P.PdfPaneCopyCommand(other).is_visible("page"))


@row(64)
def _():
    # C6 e, N1: a mark from the clone while the tab is read back: refused, the
    # PDF named. Revert: the resolution removed (reading_back(clone) False: a
    # clean tab over a mark).
    path, view, viewer, other = cloned("c6 read back.pdf", marks=1)
    ctrl_s(view)
    check("row 64 (e) the plant: the tab is read back", V.reading_back(view))
    del STATUS[:]
    P.PdfPaneUndoMarkCommand(other).run(None)
    # The key's own "again" (undo-quick review F3): ctrl+z, not "mark".
    check("row 64 (e) ctrl+z from the clone mid-read: refused, the PDF named",
          "PdfPane: c6 read back.pdf is being read back -- press ctrl+z "
          "again in a moment" in STATUS and not (unwritten(view) and not view.is_dirty()),
          repr((STATUS[-1:], unwritten(view), view.is_dirty())))
    # K4 (xplat-fix part 1, section A): ctrl+y's own "again" (no row pinned
    # it), and on macOS super+z / super+y, the keys OSX's keymap binds.
    said = {}
    for platform in ("linux", "darwin"):
        with sublime.on_platform(platform):
            for command in (P.PdfPaneUndoMarkCommand, P.PdfPaneRedoMarkCommand):
                del STATUS[:]
                command(other).run(None)
                said[platform, command.__name__] = STATUS[-1:]
    again = "PdfPane: c6 read back.pdf is being read back -- press %s again " \
        "in a moment"
    check("row 64 (e) K4: ctrl+y mid-read names ctrl+y; on macOS super+z and "
          "super+y",
          said["linux", "PdfPaneRedoMarkCommand"] == [again % "ctrl+y"]
          and said["darwin", "PdfPaneUndoMarkCommand"] == [again % "super+z"]
          and said["darwin", "PdfPaneRedoMarkCommand"] == [again % "super+y"],
          repr(said))
    del STATUS[:]
    x, y = word_point(viewer, 0)
    P.PdfPaneRemoveHereCommand(other).run(None, {"x": x, "y": y - other.y})
    check("row 64 (e) Remove this mark from the clone mid-read: refused, the "
          "PDF named", "PdfPane: c6 read back.pdf is being read back -- mark "
          "again in a moment" in STATUS, repr(STATUS[-1:]))
    run_for(2500)


@row(65)
def _():
    # C6 f: ctrl+z and ctrl+y in either view: one history. Revert:
    # _undo_instead unchanged.
    def keys(view, name):
        instead = L.on_text_command(view, name, {})
        if instead is not None:
            getattr(P, {"pdf_pane_undo_mark": "PdfPaneUndoMarkCommand",
                        "pdf_pane_redo_mark": "PdfPaneRedoMarkCommand"}[
                instead[0]])(view).run(None)
        else:
            view.run_command(name)
        sublime.drain()

    path, view, viewer, other = cloned("c6 undo.pdf", marks=1)
    keys(other, "undo")
    check("row 65 (f) the tab's mark, ctrl+z in the clone: taken back",
          not viewer.pending, repr(viewer.pending))
    keys(other, "redo")
    check("row 65 (f) ctrl+y in the clone: put back", len(viewer.pending) == 1)
    keys(view, "undo")
    check("row 65 (f) ctrl+z in the tab: taken back", not viewer.pending)


@row(66)
def _():
    # C6 g: a font-size key in the clone zooms the tab: one zoom for the buffer.
    # Revert: _zoom_instead unchanged (the clone's lines change height).
    path, view, viewer, other = cloned("c6 zoom.pdf")
    before = viewer.zoom
    instead = L.on_text_command(other, "increase_font_size", {})
    check("row 66 (g) a font-size key in the clone: the tab's zoom",
          instead is not None and instead[0] == "pdf_pane_zoom", repr(instead))
    if instead is not None:
        P.PdfPaneZoomCommand(other).run(None, **instead[1])
    run_for(500)
    check("row 66 (g) the tab's Viewer zoomed", viewer.zoom > before,
          repr((before, viewer.zoom)))


@row(67)
def _():
    # C6 h, i: master's: ctrl+s in the clone writes the marks; Nein on the tab,
    # the clone keyed with the mark; Nein on the clone, the tab keeps it; 15g,
    # then Save All with the clone in the background: refused, the mark kept.
    path, view, viewer, other = cloned("c6 save.pdf", marks=1)
    before = annots(path)
    ctrl_s(other)
    run_for(2500)
    check("row 67 (h) ctrl+s in the clone: written once, both clean",
          annots(path) == before + 1 and not view.is_dirty()
          and not other.is_dirty(), repr(annots(path)))

    fresh()
    path, view, viewer, other = cloned("c6 nein tab.pdf", marks=1)
    close(view, "nein")
    sublime.drain()
    wait_for(lambda: V.for_view(other) is not None
             and V.for_view(other).layout is not None)
    run_for(500)
    check("row 67 (i) Nein on the tab: the clone keyed, its Viewer, the mark kept, "
          "its pages laid once", other.settings().get("pdf_pane_path") == path
          and unwritten(other) == 1
          and len(shown(other.buf)) == one_set(V.for_view(other)),
          repr((unwritten(other), len(shown(other.buf)))))

    fresh()
    path, view, viewer, other = cloned("c6 nein clone.pdf", marks=1)
    close(other, "nein")
    sublime.drain()
    check("row 67 (i) Nein on the clone: the tab keeps its mark",
          V.for_view(view) is viewer and unwritten(view) == 1)

    fresh()
    path = copy_of("c6 hookless.pdf")
    view, viewer = open_tab(path)
    mark(viewer)
    other = clone(view)
    run_for(500)
    before = annots(path)
    hookless_close(view, "nein")
    close_all(WIN, "save_all")
    sublime.drain()
    check("row 67 (i) 15g, then Save All, the clone in the background: the PDF "
          "unchanged, nothing \"wrote 0\", the mark kept",
          annots(path) == before and not any("wrote 0" in m for m in STATUS)
          and other.valid, repr((annots(path), STATUS[-2:])))
    run_for(2500)


@row(68)
def _():
    # Copy > All text on this page in a clone: the clone's page, and its line in
    # the clone too (reused from the review of the first C6, F1 and F3).
    # Reverts: the tab's page; the line on the tab only.
    path, view, viewer, other = cloned("c6 copy page.pdf")
    far = viewer.n_pages() - 1
    other.y = viewer.layout.offsets()[far] + 5
    viewer.sync_wanted()
    asked = []
    real = BACKEND.text

    def text(pdf, pages, **kw):
        asked.append(list(pages))
        return real(pdf, pages, **kw)
    BACKEND.text = text
    try:
        P.PdfPaneCopyCommand(other).run(None, "page", {"x": -50, "y": 5})
        wait_for(lambda: asked, 10)
        wait_for(lambda: "copied" in other.get_status("pdfpane_sync"), 10)
    finally:
        del BACKEND.text
    check("row 68 the clone's page copied, the line in the clone",
          asked[:1] == [[far + 1]] and "copied" in other.get_status(
              "pdfpane_sync"), repr((asked, other.get_status("pdfpane_sync"))))


@row(69)
def _():
    # The one-set pin's code: one live Viewer per buffer, at attach. Revert: the
    # guard out (a second Viewer, every page laid twice).
    path, view, viewer, other = cloned("c6 second.pdf")
    other.settings().update({"pdf_pane": True, "pdf_pane_path": path})
    made = V.attach(other)
    run_for(1500)
    check("row 69 attach on a second keyed view of a live tab's buffer: refused, "
          "the pages laid once", made is None
          and len(shown(view.buf)) == one_set(viewer),
          repr((made, len(shown(view.buf)))))
    for key in ("pdf_pane", "pdf_pane_path"):
        other.settings().erase(key)
    if made is not None:
        made.close()


@row(70)
def _():
    # C6 j: a reload: the menu kept, the clone's range read at the first poll.
    path, view, viewer, other = cloned("c6 reload.pdf")
    far = viewer.n_pages() - 1
    other.y = viewer.layout.offsets()[far]
    reloaded(70, "vouched", "314")
    wait_for(lambda: V.for_view(view) is not None
             and V.for_view(view).layout is not None)
    run_for(600)
    now = V.for_view(view)
    check("row 70 (j) after a reload: the menu kept, the range read again",
          other.settings().get("context_menu")
          == V.VIEW_SETTINGS["context_menu"]
          and now.place(other).visible[0] <= far,
          repr(now.place(other).visible))


def span_point(viewer, page, lowest=False):
    """A press over `page`'s first span, or its lowest one: (x, y) in the
    Viewer's layout (word_point's arithmetic)."""
    wait_for(lambda: viewer.line_boxes.get(page) is not None, 30)
    flat = viewer.line_boxes[page]
    spans = [flat[i:i + 4] for i in range(0, len(flat), 4)]
    box = max(spans, key=lambda s: s[3]) if lowest else spans[0]
    layout = viewer.layout
    scale = float(layout.page_size(page)[0]) / float(layout.boxes[page].w_pt)
    return (viewer.paper_left() + (box[0] + box[2]) / 2.0 * scale,
            layout.offsets()[page] + layout.chrome
            + (box[1] + box[3]) / 2.0 * scale)


def marked_by(viewer, view, x, y):
    """The highlight a press at the event (x, y) in `view` makes."""
    before = list(viewer.pending)
    P.PdfPaneHighlightHereCommand(view).run(None, {"x": x, "y": y})
    wait_for(lambda: len(viewer.pending) > len(before), 10)
    # By mark id: the pending list is derived afresh (the better undo).
    known = {m.mid for m in before}
    made = [m.annot for m in viewer.pending if m.mid not in known]
    return (made[0].page, [tuple(r) for r in made[0].rects]) if made else None


@row(71)
def _():
    # NO-CLONE2 (a) far, a class 1 on the first build: the clone's layout is
    # its own. Its title lines wrap on far pages (8 of 338, 18 px each, as
    # the 143 px measured): its range is read by its own rows; a press in the
    # clone marks the word under it -- page 230's first and lowest spans
    # (126 px below the tab's place there) and page 228's first, whose own
    # title wraps; a press on a wrapped title line stays off the paper.
    # The last page's, its anchor each view's extent, with page 300's line
    # wrapped above it. Reverts: the point through the tab's Layout; the
    # page by it; the place from the page's own top, not the next line; the
    # last page not by the extents; the range by the tab's Layout; the title
    # press onto the page above.
    source = os.path.join(REPO, "tests", "fixtures", "rotated-and-large.pdf")
    aims = (("page 230's first span", 230, False),
            ("page 230's lowest span", 230, True),
            ("page 228's first span, its title wrapped", 228, False),
            ("the last page's first span, a wrapped line above", 337, False))
    alone = copy_of("c6 far alone.pdf", source)
    view, viewer = open_tab(alone)
    expected = {}
    for label, page, lowest in aims:
        # The tab on that page, as the reader sees it: since the drawn
        # window (2026-12-02) a press on a page not drawn is refused.
        viewer.tab_place.goto(page + 1, remember=False)
        x, y = span_point(viewer, page, lowest)
        expected[label] = marked_by(viewer, view, x, y - view.y)
        viewer.undo_mark()
    view.valid = False
    viewer.close()
    run_for(200)

    fresh()
    path, view, viewer, other = cloned("c6 far.pdf", source=source)
    n = viewer.n_pages()
    other.taller = {p: 18.0 for p in (160, 180, 200, 210, 220, 225, 228, 300)}
    other.y = other.text_to_layout(230)[1] - 100.0
    viewer.sync_wanted()
    check("row 71 the plant: 338 pages, the clone 144 px taller",
          n == 338 and other.layout_extent()[1]
          - viewer.layout.total_height() == 144.0, repr(n))
    check("row 71 the clone's range by its own rows: the page above, then 230",
          viewer.place(other).visible[0] == 229,
          repr(viewer.place(other).visible))
    for label, page, lowest in aims:
        if not viewer.drawn(page):
            # The clone scrolled to the page first (the last page is far
            # below 230): a press on a page not drawn is refused since the
            # drawn window, and the poll draws the clone's window.
            other.y = other.text_to_layout(page)[1] - 100.0
            viewer.sync_wanted()
            sublime.drain()
        x, y = span_point(viewer, page, lowest)
        got = marked_by(viewer, other, *in_clone(viewer, other, page, x, y))
        check("row 71 a press on %s in the clone marks it" % label,
              expected[label] is not None and got == expected[label],
              repr((got, expected[label])))
    x = span_point(viewer, 228)[0]
    title = other.text_to_layout(228)[1] + 2.0 - other.y
    check("row 71 a press on a wrapped title line: off the paper, no note "
          "offered on the page above",
          not P.PdfPaneNoteHereCommand(other).is_visible({"x": x, "y": title}))


def phantom_click(event):
    """A press on an anchor of a page image, as measured: the `subl:`
    command runs in the window's front view, whichever view was clicked,
    with the press's window point (rig "Phantom click across views",
    PdfPane off, 6/6), asked is_enabled first (the harsher reading); then
    minihtml calls the phantom's on_navigate with the href alone (PLAN,
    CLICK_HREF: both, in that order). A plain left click off an anchor
    runs nothing (NO-CLONE2 on b00ccb3, arm 2), as at master: his open
    item "Left-click focuses an unfocused pane"."""
    command = P.PdfPanePageClickCommand(WIN.active_view())
    if command.is_enabled(event):
        command.run(None, event)
    callback = next(p.on_navigate for p in shown(WIN.active_view().buf)
                    if p.on_navigate is not None)
    callback(V.CLICK_HREF)
    sublime.drain()


def pt_to_layout(viewer, page, x_pt, y_pt):
    """A point of `page` in points, in the Viewer's layout."""
    layout = viewer.layout
    scale = float(layout.page_size(page)[0]) / float(layout.boxes[page].w_pt)
    return (viewer.paper_left() + x_pt * scale,
            layout.offsets()[page] + layout.chrome + y_pt * scale)


@row(72)
def _():
    # NO-CLONE2 on 78b53ff, F2, and on b00ccb3, F5: the tab in front, the
    # clone in the second group with rows of its own. A link clicked in the
    # clone moves the clone to its target, by its own rows, the tab's place
    # and back stack untouched, and the keyboard ends in the clone, after
    # the on_navigate that follows the command too; the same with the clone
    # in front. (A plain left click off an anchor focuses no view, as at
    # master: his open item "Left-click focuses an unfocused pane".)
    # Reverts: the press read in the front view; the focus given to the
    # tab; on_navigate focusing again; the link through goto (the tab moves);
    # the clone's point without its own rows (the link missed); the clone
    # scrolled by the tab's Layout, or by the target's line top without the
    # next-line anchor; is_enabled by the front view alone.
    path, view, viewer, other = cloned("c6 click.pdf")
    WIN.groups, other.group, other.left = 2, 1, 840.0
    WIN.focus_view(view)
    wait_for(lambda: viewer.links_by_page, 30)
    # These rows are the clone's routing (F2, F5): the landing a page-top
    # jump, as they were written; the precise landing in a clone is
    # jumps_probe's L9.
    for links in viewer.links_by_page.values():
        for each in links:
            each.spot = None
    link = next(link for page in sorted(viewer.links_by_page)
                for link in viewer.links_by_page[page]
                if link.target is not None and link.target > link.page + 1)
    # Wrapped lines above, and the target's own title wrapped: its image
    # starts that much lower in the clone (the review of the fix rounds, F1).
    other.taller = {2: 18.0, 5: 18.0, link.target: 18.0}
    tab_at, back = view.y, list(viewer.tab_place.back)
    x, y = pt_to_layout(viewer, link.page, (link.box[0] + link.box[2]) / 2.0,
                        (link.box[1] + link.box[3]) / 2.0)
    other.y = other.text_to_layout(link.page)[1] - 50.0
    ex, ey = in_clone(viewer, other, link.page, x, y)
    phantom_click({"x": ex + other.left, "y": ey, "button": 1,
                   "modifier_keys": {}})
    target = link.target
    image_top = other.text_to_layout(target + 1)[1] \
        - viewer.layout._page_heights()[target]
    check("row 72 F2, F5: a link clicked in the clone moves the clone to "
          "page %d's image, by its own rows; the tab's place and back stack "
          "untouched; the keyboard ends in the clone" % (target + 1),
          abs(other.y - image_top) < 0.5 and view.y == tab_at
          and viewer.tab_place.back == back and WIN.active_view().id() == other.id(),
          repr((other.y, image_top, view.y, viewer.tab_place.back,
                WIN.active_view().id() == view.id())))
    check("row 72 F2: the clone's range read there",
          viewer.place(other).visible[0] == target,
          repr(viewer.place(other).visible))
    check("row 72 (2.6a) the link's jump on the clone's own back stack",
          len(viewer.place(other).back) == 1,
          repr(viewer.place(other).back))

    # The clone in front this time: the command runs in the clone itself,
    # a view with no Viewer of its own.
    other.y = other.text_to_layout(link.page)[1] - 50.0
    WIN.focus_view(other)
    phantom_click({"x": ex + other.left, "y": ey, "button": 1,
                   "modifier_keys": {}})
    check("row 72 F2, F5: the clone in front, the same link: the clone "
          "moves and keeps the keyboard",
          abs(other.y - image_top) < 0.5 and view.y == tab_at
          and WIN.active_view().id() == other.id(),
          repr((other.y, image_top, view.y, WIN.active_view().id() == view.id())))

    # The control: the same link in the tab, the tab in front -- scrolled
    # to it first, so the press lies inside the tab's pane (triage 076: at
    # the tab's own scroll it lay ~16000 px below it, and only pressed()'s
    # fallback to the front view placed it).
    WIN.focus_view(view)
    view.y = y - 300.0
    event = {"x": x, "y": y - view.y, "button": 1, "modifier_keys": {}}
    found = P.PdfPanePageClickCommand(WIN.active_view()).clicked(event)
    phantom_click(event)
    check("row 72 control: the press inside the tab's pane: clicked() names "
          "the tab, not the fallback",
          found is not None and found.id() == view.id(), repr(found))
    check("row 72 control: the link in the tab moves the tab, which keeps "
          "the keyboard; the clone stays",
          abs(view.y - viewer.layout.page_top(target)) < 0.5
          and abs(other.y - image_top) < 0.5 and WIN.active_view().id() == view.id(),
          repr((view.y, viewer.layout.page_top(target), other.y)))


@row(73)
def _():
    # The review's row 91 (the fix rounds): from_clone and to_clone are each
    # other's inverse on the paper, with wrapped lines on pages 0, 5, 10 and
    # the last -- 4 points a page across pages 0, 1, 5, 6, 10, n-2, n-1;
    # _line_at at its bounds; a press in the clone's extra title rows of
    # page 5 is off the paper.
    path, view, viewer, other = cloned("c6 inverse.pdf")
    n = viewer.n_pages()
    other.taller = {0: 31.0, 5: 40.0, 10: 17.0, n - 1: 23.0}
    layout = viewer.layout
    bad = []
    for page in (0, 1, 5, 6, 10, n - 2, n - 1):
        top = layout.offsets()[page] + layout.chrome
        height = layout._page_heights()[page]
        for share in (0.0, 0.25, 0.5, 0.99):
            y = top + share * height
            back = viewer.from_clone(other, 0.0, viewer.to_clone(other, y))[1]
            if abs(back - y) > 1e-6:
                bad.append((page, share, y, back))
    check("row 73 from_clone(to_clone(y)) == y at 28 points: pages 0, wrapped "
          "and last", not bad, repr(bad[:3]))
    tops = [V._line_top(other, line) for line in range(n)]
    check("row 73 _line_at at its bounds: below every row, past every row, on "
          "a row top, just above it, one line",
          V._line_at(other, n, lambda top: top <= -1.0) == 0
          and V._line_at(other, n, lambda top: top <= tops[-1] + 1e9) == n - 1
          and V._line_at(other, n, lambda top: top <= tops[3]) == 3
          and V._line_at(other, n, lambda top: top <= tops[3] - 0.001) == 2
          and V._line_at(other, 1, lambda top: False) == 0)
    y = viewer.from_clone(other, 0.0, V._line_top(other, 5) + 10.0)[1]
    check("row 73 a press in the clone's extra title rows of page 5: off the "
          "paper", layout.point_at(300, y) is None, repr(y))


def key(view, **args):
    """A PdfPane key in `view`, as its binding runs it: pdf_pane_scroll."""
    P.PdfPaneScrollCommand(view).run(None, **args)
    sublime.drain()


@row(74)
def _():
    # His key spec (2026-11-05) in a plain tab, against master's: Home the
    # first page's top (master's y 0, the same); End the LAST PAGE'S TOP
    # (master: the document's bottom); PgDn the next page's top, PgUp from
    # a page's middle that page's top, from its top the page above's
    # (master: 0.92 of a viewport), and PgDn on the last page the document's
    # bottom (PT2); space and the arrows unchanged; none of them a back
    # entry; pdf_pane_view on the tab. Reverts: PgUp without Q-G's middle
    # rule; End to the bottom; PgDn on the last page to its top.
    path, view, viewer, other = cloned("c6b keys.pdf")
    tab = viewer.tab_place
    tops = [viewer.layout.page_top(i) for i in range(viewer.n_pages())]
    height = view.viewport_extent()[1]
    # The view's own extent a few px off the Layout's, as Sublime's is
    # until a calibrate (no poll runs in this row): the bottom PgDn goes to
    # is the view's, and a bottom taken from the Layout must show. The
    # model's tab answers the Layout's height since fresh-open landings'
    # step 0, which hid that (the review of a6d9dd5, H-1).
    laid = view.layout_extent()[1] + 7.0
    view.layout_extent = lambda: (800.0, laid)
    view.y = tops[3] + 300.0
    key(view, by="page", amount=1)
    down = view.y
    view.y = tops[4] + 300.0
    key(view, by="page", amount=-1)
    up_middle = view.y
    key(view, by="page", amount=-1)
    up_top = view.y
    # PT2, his answer: PgDn on the last page goes to the document's
    # bottom, and pressed again there does nothing.
    bottom = max(0.0, view.layout_extent()[1] - height)
    view.y = tops[-1] + 50.0
    key(view, by="page", amount=1)
    last_down = view.y
    key(view, by="page", amount=1)
    last_again = view.y
    key(view, to="end")
    end = view.y
    key(view, to="start")
    home = view.y
    view.y = 1000.0
    key(view, by="viewport", amount=0.92)
    space = view.y
    view.y = 1000.0
    key(view, by="viewport", amount=-0.15)
    arrow = view.y
    check("row 74 PgDn: the next page's top; PgUp from a page's middle: its "
          "top, then the page above's", (down, up_middle, up_top)
          == (tops[4], tops[4], tops[3]),
          repr(((down, up_middle, up_top), (tops[4], tops[3]))))
    check("row 74 End: the last page's top, not the bottom; Home: page 1",
          end == tops[-1] and home == 0.0, repr((end, tops[-1], home)))
    check("row 74 (PT2) PgDn on the last page: the document's bottom; again "
          "there, nothing", last_down == bottom == last_again
          and bottom > tops[-1] + 50.0, repr((last_down, last_again, bottom)))
    check("row 74 space and up as before: 0.92 and 0.15 of a viewport",
          abs(space - (1000.0 + 0.92 * height)) < 0.5
          and abs(arrow - (1000.0 - 0.15 * height)) < 0.5, repr((space, arrow)))
    check("row 74 no back entry from any of them; the keys' context on the "
          "tab", tab.back == [] and view.settings().get("pdf_pane_view") is True,
          repr((tab.back, view.settings().get("pdf_pane_view"))))
    bindings = []
    import json
    import re as regex
    with open(os.path.join(REPO, "Default (Linux).sublime-keymap")) as fh:
        for binding in json.loads(regex.sub(r"//.*", "", fh.read())):
            if binding.get("keys") in (["pageup"], ["pagedown"], ["end"]):
                bindings.append((binding["keys"][0], binding.get("args")))
    check("row 74 the bindings: PgUp and PgDn by page, End to the end",
          sorted(bindings) == [("end", {"to": "end"}),
                               ("pagedown", {"by": "page", "amount": 1}),
                               ("pageup", {"by": "page", "amount": -1})],
          repr(bindings))


@row(75)
def _():
    # C6b (2.6a): in a clone every command does what it does in the tab,
    # acting on the view he is in: his keys move the clone alone; Go to page
    # jumps the clone with a back entry there, and Back takes it back, the
    # tab's own history untouched; ctrl+s there with nothing to write is the
    # tab's "nothing to save", no save started; Extract text reads the
    # clone's page; a diagnostic says where to run it; with the tab still
    # loading, nothing. Reverts: the commands by self.view's own Viewer (the
    # clone gets nothing); goto through the tab's place (the tab moves).
    path, view, viewer, other = cloned("c6b commands.pdf")
    # The clone's rows its own above the pages it jumps between (P2): its
    # Back is mapped through them.
    other.taller = {2: 18.0, 10: 18.0}
    here = viewer.place(other)
    tops = [viewer.layout.page_top(i) for i in range(viewer.n_pages())]
    tab_at = view.y
    other.y = here.from_layout(tops[3]) + 300.0
    key(other, by="page", amount=1)
    check("row 75 PgDn in the clone: the clone's next page's top, the tab "
          "unmoved", abs(other.y - here.from_layout(tops[4])) < 0.5
          and view.y == tab_at, repr((other.y, view.y)))
    P.PdfPaneGotoPageCommand(other).run(None, page=20)
    sublime.drain()
    jumped = other.y
    P.PdfPaneGoBackCommand(other).run(None)
    sublime.drain()
    check("row 75 Go to page and Back in the clone: the clone jumps and comes "
          "back; the tab and its history untouched",
          abs(jumped - here.from_layout(tops[19])) < 0.5
          and abs(other.y - here.from_layout(tops[4])) < 0.5
          and view.y == tab_at and viewer.tab_place.back == []
          and here.forward, repr((jumped, other.y, viewer.tab_place.back)))
    del STATUS[:]
    saved_before = annots(path)
    ctrl_s(other)
    run_for(500)
    check("row 75 ctrl+s in the clone with nothing to write: the tab's "
          "nothing to save, no save", any("nothing to save" in line
                                          for line in STATUS)
          and annots(path) == saved_before and not other.is_dirty(),
          repr(STATUS[-2:]))
    asked = []
    real = BACKEND.text
    BACKEND.text = lambda pdf, pages, **kw: (asked.append(list(pages)),
                                             real(pdf, pages, **kw))[1]
    try:
        P.PdfPaneExtractTextCommand(other).run(None)
        wait_for(lambda: asked, 10)
        run_for(300)
    finally:
        del BACKEND.text
    check("row 75 Extract text in the clone: the clone's page",
          asked[:1] == [[5]], repr(asked))

    fresh()
    BACKEND.gate.clear()                # the tab's geometry still to come
    try:
        path, view, at_return = opens("c6b loading.pdf")
        sublime.drain()
        other = clone(view)
        check("row 75 a clone of a tab still loading: its commands offer "
              "nothing", not P.PdfPaneGotoPageCommand(other).is_enabled()
              and not P.PdfPaneScrollCommand(other).is_enabled())
    finally:
        BACKEND.gate.set()
    wait_for(lambda: loaded(view))
    run_for(300)


@row(76)
def _():
    # C6b, F-STATUS and F-DRESS: each view's status line names its own page
    # with the buffer's zoom; a line about the document (the find's count)
    # is on every view; the clone wears the tab's furniture. Reverts: the
    # status the tab's only; the dress left out of y_everywhere.
    path, view, viewer, other = cloned("c6b status.pdf")
    far = viewer.n_pages() - 1
    other.y = viewer.place(other).from_layout(viewer.layout.page_top(far))
    viewer.sync_wanted()
    viewer.update_status()
    tab_line = view.get_status("pdfpane")
    clone_line = other.get_status("pdfpane")
    check("row 76 F-STATUS: each view's line names its own page",
          tab_line.startswith("Page 1 / %d" % viewer.n_pages())
          and clone_line.startswith("Page %d / %d" % (far + 1,
                                                      viewer.n_pages()))
          and "100%" in clone_line, repr((tab_line, clone_line)))
    viewer.set_find_status("PdfPane: 3 of 9")
    check("row 76 F-STATUS: the find's line on every view of the buffer",
          view.get_status(V.FIND_STATUS_KEY) == "PdfPane: 3 of 9"
          == other.get_status(V.FIND_STATUS_KEY),
          repr(other.get_status(V.FIND_STATUS_KEY)))
    check("row 76 F-DRESS: the clone wears the tab's furniture",
          all(other.settings().get(key) == value
              for key, value in V.VIEW_SETTINGS.items()),
          repr({key: other.settings().get(key) for key in V.VIEW_SETTINGS
                if other.settings().get(key) != V.VIEW_SETTINGS[key]}))


@row(77)
def _():
    # C6b, 2.6c's pwfocus rows (T-wrong-1, the _in_front rule): a clone of a
    # locked tab is locked. Its activation asks for the tab's password, in
    # the clone's window, with the clone in front; Reload in it asks after
    # a decline; the answer opens the tab. Reverts: _locked_now and _in_front
    # by the view itself (the clone in front asks nothing).
    fresh()
    source = encrypted("c6b locked source.pdf")
    path, view, at_return = opens("c6b locked.pdf", "a shift+click above",
                                  source=source)
    wait_for(lambda: view.id() in V._locked, 10)
    wait_for(lambda: PANELS.up is not None, 10)
    other = clone(view)
    L.on_clone(other)
    elsewhere = View(Buf(os.path.join(folder(), "elsewhere.txt"), "x\n"), WIN)
    activate(elsewhere)                 # the ask is withdrawn, not declined
    run_for(300)
    withdrawn = PANELS.up is None
    activate(other)                     # the clone in front
    run_for(300)
    asked = wait_for(lambda: PANELS.up is not None, 10)
    check("row 77 a locked tab's clone in front: the tab's password asked "
          "there", withdrawn and asked and WIN.active.id() == other.id(),
          repr((withdrawn, asked)))
    PANELS.cancel()                     # Escape: the tab declined
    run_for(300)
    P.PdfPaneReloadCommand(other).run(None)
    run_for(300)
    again = wait_for(lambda: PANELS.up is not None, 10)
    PANELS.answer(PASSWORD)
    opened = wait_for(lambda: loaded(view), 20)
    run_for(500)
    check("row 77 Reload in the clone after a decline asks again; the answer "
          "opens the tab, which the clone shows", again and opened
          and V.viewer_of(other) is V.for_view(view), repr((again, opened)))

    # C1: Open PDF from the palette in a locked tab's clone asks too: the
    # tab declined (Escape with it in front), its clone looked at (asks
    # nothing: the decline is the tab's), then Open there.
    fresh()
    path, view = locked_front("c6b locked open.pdf")
    activate(view)
    PANELS.cancel()
    answered()
    other = clone(view)
    L.on_clone(other)
    activate(other)
    answered()
    run_for(300)
    asked_before = PANELS.up is not None
    P.PdfPaneOpenCommand(WIN).run()
    answered()
    run_for(300)
    check("row 77 (C1) Open PDF from the palette in the clone asks for the "
          "tab's password", not asked_before
          and wait_for(lambda: PANELS.up is not None, 10),
          repr((asked_before, STATUS[-2:], P._declined, view.id())))
    PANELS.cancel()
    run_for(300)


@row(78)
def _():
    # C6b, a place across what reflows or hands over: (V2) a zoom keeps each
    # view on its own content -- the tab's page and a far clone's; (V7) the
    # view he keeps at a hand-over keeps its Back; (W4) so does the survivor
    # of a tab closed with no hook, adopted; (FINDING 6) on both roads the
    # heir keeps its point on the page. Reverts: one anchor (the far clone
    # loses its page); the place left behind at the hand-over; the survivor's
    # place taken after the orphan closed; the page only (the heir at its top).
    path, view, viewer, other = cloned("c6b zoom.pdf")
    tab, here = viewer.tab_place, viewer.place(other)
    layout = viewer.layout
    view.y = layout.page_top(1) + 200.0
    other.y = here.from_layout(layout.page_top(40) + 300.0)
    viewer.sync_wanted()
    before = (tab.reader_anchor(), here.reader_anchor())
    viewer.set_zoom(1.5)
    run_for(300)
    after = (tab.reader_anchor(), here.reader_anchor())
    check("row 78 (V2) a zoom keeps each view on its content: the tab's page "
          "and the far clone's", [a[0] for a in after] == [b[0] for b in before]
          and all(abs(a[1] - b[1]) < 1e-3 for a, b in zip(after, before)),
          repr((before, after)))

    # X-CLONE-FIT: Fit to width in a clone half the tab's width.
    fresh()
    path, view, viewer, other = cloned("c6b fit.pdf")
    other.width_px = 420.0
    P.PdfPaneZoomCommand(other).run(None, fit="width")
    run_for(300)
    # Each view's fit room (batch1 F-3; inline pages: its viewport less the
    # host line's reserve and a side each way): room(420) / room(840).
    check("row 78 (X-CLONE-FIT) Fit to width in a clone half as wide: the "
          "buffer's zoom the clone's fit room over the tab's",
          abs(viewer.zoom - room(420.0) / room(840.0)) < 1e-6,
          repr((viewer.zoom, room(420.0) / room(840.0))))

    for road in ("a hand-over (Nein on the tab)", "15g's adoption"):
        fresh()
        path, view, viewer, other = cloned("c6b back %s.pdf" % road[:6])
        P.PdfPaneGotoPageCommand(other).run(None, page=30)
        sublime.drain()
        place = viewer.place(other)
        other.y = place.from_layout(viewer.layout.position_from_anchor(29, 0.5))
        run_for(300)
        history, left = list(place.back), place.reader_anchor()
        if road.startswith("a hand"):
            close(view, "nein")
        else:
            hookless_close(view, "nein")
            activate(other)
        sublime.drain()
        wait_for(lambda: V.for_view(other) is not None
                 and V.for_view(other).layout is not None)
        run_for(300)
        heir = V.for_view(other)
        check("row 78 (%s) the view he keeps keeps its Back"
              % ("V7" if road.startswith("a hand") else "W4"),
              history and heir is not None and heir.tab_place.back == history,
              repr((road, history, heir.tab_place.back if heir else None)))
        kept = heir.tab_place.reader_anchor() if heir else None
        check("row 78 (FINDING 6, %s) the heir keeps its place, not only its "
              "page" % road, left[0] == 29 and kept and kept[0] == 29
              and abs(kept[1] - left[1]) < 1e-3, repr((left, kept)))


@row(79)
def _():
    # PT1 (the review of C6b): his own per-view toggles on a PdfPane tab --
    # View > Word Wrap, a gutter, line numbers -- stay his across his clicks
    # into it, as at master; a new clone is still dressed. Revert: the dress
    # at every activation (his toggles go back).
    path, view, viewer, other = cloned("c6b toggles.pdf")
    for key in ("word_wrap", "gutter", "line_numbers"):
        view.settings().set(key, True)
    activate(other)
    activate(view)
    run_for(300)
    check("row 79 (PT1) his toggles on the tab stay across activations",
          all(view.settings().get(key) is True
              for key in ("word_wrap", "gutter", "line_numbers")),
          repr({key: view.settings().get(key)
                for key in ("word_wrap", "gutter", "line_numbers")}))
    third = clone(view)
    L.on_activated(third)
    L.on_clone(third)
    check("row 79 (PT1) and a new clone is dressed",
          third.settings().get("word_wrap") is False
          and third.settings().get("gutter") is False
          and third.settings().get("pdf_pane_view") is True,
          repr(sorted(third.settings())))


@row(80)
def _():
    # P2 (the review of C6b): a clone's page is its own pdf_pane_page and
    # never the places file's, which keeps the document's last place, the
    # tab's; a rewrite of the buffer collapses every view's selection
    # (F-SEL). Reverts: the clone's page written to the places file; the
    # tab's selection collapsed alone.
    path, view, viewer, other = cloned("c6b places.pdf")
    view.y = viewer.layout.page_top(4)
    other.y = viewer.place(other).from_layout(viewer.layout.page_top(40))
    for _ in range(3):
        viewer.sync_wanted()
        viewer.update_status()
    check("row 80 (P2) the places file keeps the tab's page; the clone's is "
          "its own pdf_pane_page", V.remembered_page(path) == 5
          and other.settings().get("pdf_pane_page") == 41
          and view.settings().get("pdf_pane_page") == 5,
          repr((V.remembered_page(path), other.settings().get("pdf_pane_page"),
                view.settings().get("pdf_pane_page"))))
    other.sel().clear()
    other.sel().add(sublime.Region(3, 9))
    viewer.write_buffer()
    run_for(200)
    check("row 80 (P2, F-SEL) a rewrite collapses the clone's selection too",
          [(r.a, r.b) for r in other.sel()] == [(0, 0)],
          repr([(r.a, r.b) for r in other.sel()]))


@row(81)
def _():
    # NO-CLONE3 on f6499ec, FINDING 2: ctrl+s in a far clone jumped it to the
    # document's end, once in 23 saves. The road, forced: Sublime's read-back
    # lands between the poll's size check and its read of the clone's rows
    # (the poll is on the async thread). Those rows are the bytes' lines,
    # all above the clone's y, so the clone reads as the last page, poll
    # keeps that as its last_anchor, and the repair puts the clone there.
    # The tab reads no rows, so it cannot do this. The second pass plants what
    # the rig read a moment after that (113952, save 0): the last row back at
    # its page's y, the bytes still in the buffer, so only the size question
    # tells. Reverts: the reading kept; rows_laid without the size question.
    def far_clone_saved(name, last_row_laid_after_the_read):
        path, view, viewer, other = cloned(name, marks=1)
        far = viewer.place(other)
        page = 40
        other.y = far.from_layout(viewer.layout.page_top(page))
        run_for(300)
        before = other.y
        real_ours = viewer.buffer_is_ours
        real_read = far.to_layout
        real_line_top = V._line_top
        read_model = globals()["read_into"]
        standing = []
        read = []

        def rows_read(y):
            answer = real_read(y)
            read.append(answer)
            return answer

        def line_top(of_view, line):
            # From the read on -- and since fresh-open landings (design 3)
            # the poll asks whether the view reads BEFORE it reads the
            # rows, so the plant stands from the start of that poll: the
            # rig's last row back at its page's y, the bytes in.
            if of_view.id() == other.id() \
                    and line == viewer.n_pages() - 1:
                return viewer.layout.offsets()[line]
            return real_line_top(of_view, line)

        def read_under_a_poll(*args, **kwargs):
            read_model(*args, **kwargs)
            if standing or real_ours():
                return                  # one read, its bytes in the buffer
            standing.append(True)
            asked = []

            def size_read_before_the_bytes():
                # The bytes land under the poll's read of the rows: every
                # size question before it (the poll's own, and reads()'s
                # since fresh-open landings) saw the pages.
                asked.append(1)
                return True if not read else real_ours()
            viewer.buffer_is_ours = size_read_before_the_bytes
            far.to_layout = rows_read
            if last_row_laid_after_the_read:
                V._line_top = line_top
            try:
                viewer.poll()
            finally:
                del viewer.buffer_is_ours
                V._line_top = real_line_top
                far.__dict__.pop("to_layout", None)
        globals()["read_into"] = read_under_a_poll
        try:
            ctrl_s(other)
            run_for(2500)               # the repair, then the read-back's end
        finally:
            globals()["read_into"] = read_model
        return (viewer, other, far, page, standing, before,
                not last_row_laid_after_the_read or read)

    viewer, other, far, page, standing, before, planted = far_clone_saved(
        "c6b far save laid.pdf", True)
    check("row 81 (FINDING 2) the last row laid again over the bytes: only "
          "the size tells, and the far clone stays on its page",
          standing and planted and viewer.buffer_is_ours()
          and abs(other.y - before) < 1.0 and far.current_page() == page,
          repr((standing, len(planted), other.y, before, far.current_page())))
    fresh()
    viewer, other, far, page, standing, before, planted = far_clone_saved(
        "c6b far save.pdf", False)
    check("row 81 (FINDING 2) a poll under the read-back's landing: the far "
          "clone stays on its page", standing and viewer.buffer_is_ours()
          and abs(other.y - before) < 1.0 and far.current_page() == page,
          repr((standing, other.y, before, far.current_page())))

    # The same read in write_buffer's other window: its lines written, the
    # images not pushed. No jump by itself, but a wrong last_anchor stands
    # for the next rewrite, and a clone's page is not written from it.
    readings = []
    real_push = viewer.apply_phantoms

    def poll_before_the_push(*blocks, **reflow):
        viewer.apply_phantoms = real_push
        viewer.poll()
        readings.append((far.last_anchor[0], far.current_page(),
                         other.settings().get("pdf_pane_page")))
        real_push(*blocks, **reflow)
    viewer.apply_phantoms = poll_before_the_push
    viewer.rebuild_buffer()
    run_for(300)
    del viewer.apply_phantoms
    check("row 81 a poll between write_buffer's lines and its images: the "
          "clone's reading not taken", readings == [(page, page, page + 1)],
          repr(readings))


@row(82)
def _():
    # NO-CLONE3, FINDING 4 (master too): Back after a Contents entry goes to
    # where he was before the panel, not nowhere: the preview has already
    # moved the view when the entry is chosen. In a tab and in a clone.
    # Revert: goto's own push, from the previewed page.
    path, view, viewer, other = cloned("c6b outline.pdf")
    wait_for(lambda: viewer.outline_state == "ready", 30)
    panels = []
    real_panel = Win.show_quick_panel

    def recorded(self, items, on_select, flags=0, selected=-1,
                 on_highlight=None):
        sublime.checked_quick_panel(items, on_select, flags, selected,
                                    on_highlight)
        panels.append((on_select, on_highlight))
    Win.show_quick_panel = recorded
    try:
        for name, here in (("the tab", view), ("the clone", other)):
            place = viewer.place(here)
            here.y = place.from_layout(viewer.layout.page_top(3)) + 40.0
            run_for(200)
            before = here.y
            P.PdfPaneOutlineCommand(here).run(None)
            sublime.drain()
            on_select, on_highlight = panels[-1]
            last = len(viewer.outline) - 1
            on_highlight(last)
            sublime.drain()
            previewed = here.y
            on_select(last)
            sublime.drain()
            chosen = here.y
            P.PdfPaneGoBackCommand(here).run(None)
            sublime.drain()
            check("row 82 (FINDING 4) Back after a Contents entry in %s: where "
                  "he was before the panel" % name, previewed != before
                  and chosen == previewed and abs(here.y - before) < 1.0,
                  repr((before, previewed, here.y)))
    finally:
        Win.show_quick_panel = real_panel


@row(83)
def _():
    # NO-CLONE3, FINDING 5 (master too): ctrl+g opens with the page number
    # selected, so typing replaces it. The model's panel opens as the rig read
    # one: the caret at the end, nothing selected. Revert: no selection.
    path, view, viewer, other = cloned("c6b goto.pdf")
    P.PdfPaneGotoPageCommand(view).run(None)
    widget = PANELS.widgets[-1]
    check("row 83 (FINDING 5) Go to page: the number selected, so what he "
          "types replaces it", widget.text == "1"
          and [(r.a, r.b) for r in widget.sel()] == [(0, len(widget.text))],
          repr((widget.text, [(r.a, r.b) for r in widget.sel()])))
    PANELS.cancel()
    sublime.drain()

    # A note's body keeps its caret at the end on a panel that hands the text
    # back selected, the one report of it (2026-08-28): a character typed
    # must not take the body. Revert: the note's caret left to the panel.
    fresh()
    path = copy_of("c6b note caret.pdf", SMALL)
    saved_notes(path, ["the body"])
    view, viewer = open_tab(path)
    annots_ready(viewer)
    real_show = PANELS.show

    def selected_at_birth(*args, **kwargs):
        widget = real_show(*args, **kwargs)
        del widget.selection[:]
        widget.selection.append(sublime.Region(0, widget.size()))
        return widget
    PANELS.show = selected_at_birth
    try:
        open_note(view, viewer, record_of(viewer, "the body"))
    finally:
        del PANELS.show
    check("row 83 a note's body: the caret at its end, whatever the panel "
          "gave", PANELS.widgets[-1].caret_at_end(),
          repr([(r.a, r.b) for r in PANELS.widgets[-1].sel()]))
    PANELS.cancel()
    sublime.drain()


@row(84)
def _():
    # 842b6c1's guard: a hand-over takes the heir's point only from pages
    # there are: reading a clone's rows in an empty layout raises, inside the
    # on_pre_close that has the heir still to attach. The place comes back
    # either way (its Back). Reverts: the layout alone; no question.
    path, view, viewer, other = cloned("c6b heir guard.pdf")
    laid, place = viewer.layout, viewer.place(other)
    viewer.layout = type(laid)([])
    other.settings().erase("pdf_pane_anchor")
    taken = viewer.taken_place(other)
    check("row 84 an empty layout: the place back, no point left",
          taken is place and other.settings().get("pdf_pane_anchor") is None,
          repr(other.settings().get("pdf_pane_anchor")))
    viewer.places[other.id()] = place
    viewer.layout = None
    taken = viewer.taken_place(other)
    check("row 84 no layout: the place back, no point left",
          taken is place and other.settings().get("pdf_pane_anchor") is None,
          repr(other.settings().get("pdf_pane_anchor")))
    viewer.places[other.id()] = place
    viewer.layout = laid


# ------------------------------------------- links in side by side, Split View
# His report (2026-11-17), reproduced by the dev rig (fs-links): with two
# sheets selected in ONE group (side by side, File > Split View), the first
# click on a link in the unfocused one only took the focus, and a press in a
# Split View clone did nothing. A press belongs to the one view on screen --
# per group its selected sheets and its active view -- whose own viewport
# holds the window point. Each row sets WIN.active = None before its own
# focus_view: the model's View() makes a new view active without making it
# its group's front, so the focus would otherwise be a no-op.


def press_in(pressed, event):
    """A press on an anchor in `pressed`: the subl: command in the window's
    FRONT view with the window point, is_enabled first (measured, as
    phantom_click), then the on_navigate of the PRESSED view's buffer with
    the href alone (fs-links: LK-NAVIGATE on P's phantom). phantom_click
    takes the front view's buffer, so it cannot model F | P. Whether the
    command ran."""
    window = pressed.window()
    command = P.PdfPanePageClickCommand(window.active_view())
    ran = command.is_enabled(event)
    if ran:
        command.run(None, event)
    callback = next(p.on_navigate for p in shown(pressed.buf)
                    if p.on_navigate is not None)
    callback(V.CLICK_HREF)
    sublime.drain()
    return ran


def a_link(viewer):
    """A link at least two pages ahead of its own page."""
    wait_for(lambda: viewer.links_by_page, 30)
    # These rows are the clone's routing (F2, F5): the landing a page-top
    # jump, as they were written; the precise landing in a clone is
    # jumps_probe's L9.
    for links in viewer.links_by_page.values():
        for each in links:
            each.spot = None
    return next(link for page in sorted(viewer.links_by_page)
                for link in viewer.links_by_page[page]
                if link.target is not None and link.target > link.page + 1)


def link_point(viewer, link):
    """The middle of `link`, in the tab's layout."""
    return pt_to_layout(viewer, link.page, (link.box[0] + link.box[2]) / 2.0,
                        (link.box[1] + link.box[3]) / 2.0)


def tab_event(view, x, y):
    """The window point of layout (x, y) in the tab `view`, scrolled so it
    shows."""
    view.y = y - 50.0
    return {"x": x + view.left, "y": y - view.y, "button": 1,
            "modifier_keys": {}}


def at_target(viewer, view, target):
    return abs(view.y - viewer.layout.page_top(target)) < 0.5


def clone_event(viewer, other, link):
    """The window point of `link` in the clone `other`, scrolled so it
    shows, read by the clone's own rows."""
    x, y = link_point(viewer, link)
    other.y = other.text_to_layout(link.page)[1] - 50.0
    ex, ey = in_clone(viewer, other, link.page, x, y)
    return {"x": ex + other.left, "y": ey, "button": 1, "modifier_keys": {}}


def image_top(viewer, other, target):
    """Where page `target`'s image starts in the clone `other`."""
    return other.text_to_layout(target + 1)[1] \
        - viewer.layout._page_heights()[target]


@row(85)
def _():
    # F | P in one group, F focused (his report 1): the first press on a
    # link in P follows it. Reverts: master's candidates (each group's
    # active view only); the press mapped through the front view's place.
    view, viewer = open_tab(copy_of("lf one.pdf"))
    f = text_tab(os.path.join(folder(), "F.txt"), "text\n")
    f.left, view.left = 0.0, 840.0
    select(WIN, f, view)
    WIN.active = None
    WIN.focus_view(f)
    link = a_link(viewer)
    x, y = link_point(viewer, link)
    ran = press_in(view, tab_event(view, x, y))
    check("row 85 F | P, F focused: the first press follows in P, P has the "
          "keyboard, the pair stays selected",
          ran and at_target(viewer, view, link.target)
          and WIN.active_view().id() == view.id()
          and selected(WIN) == {0: sorted([f.id(), view.id()])},
          repr((ran, view.y, viewer.layout.page_top(link.target),
                WIN.active_view().id(), view.id(), selected(WIN))))


@row(86)
def _():
    # P | P' (Split View) in one group, P focused (his report 2): a press on
    # a link in P' moves P' by its own rows. Reverts: master's candidates;
    # the press read and focused in the tab; mapped through the front view.
    path, view, viewer, other = cloned("lf split.pdf")
    other.group, other.left = 0, 840.0
    select(WIN, view, other)
    WIN.active = None
    WIN.focus_view(view)
    link = a_link(viewer)
    event = clone_event(viewer, other, link)
    tab_at = view.y
    ran = press_in(other, event)
    top = image_top(viewer, other, link.target)
    check("row 86 P | P', P focused: the press in P' moves P', P stays, P' has "
          "the keyboard, the pair stays selected",
          ran and abs(other.y - top) < 0.5 and view.y == tab_at
          and WIN.active_view().id() == other.id()
          and selected(WIN) == {0: sorted([view.id(), other.id()])},
          repr((ran, other.y, top, view.y, tab_at,
                WIN.active_view().id(), other.id(), selected(WIN))))


@row(87)
def _():
    # F | P' with the tab P hidden (not selected) in the same group, before
    # P' in tab order, its stale geometry holding the same point: the press
    # resolves P', not P. Master focused the hidden tab, which collapsed his
    # selection to P (P5). Reverts: master's candidates; every view of the
    # group asked (hidden ones too); the press read and focused in the tab.
    path, view, viewer, other = cloned("lf hidden.pdf")
    f = text_tab(os.path.join(folder(), "F.txt"), "text\n")
    other.group, other.left, view.left, f.left = 0, 840.0, 840.0, 0.0
    select(WIN, f, other)
    WIN.active = None
    WIN.focus_view(f)
    link = a_link(viewer)
    x, y = link_point(viewer, link)
    view.y = y - 50.0                   # stale: the hidden tab shows the link there
    event = clone_event(viewer, other, link)
    tab_at = view.y
    ran = press_in(other, event)
    top = image_top(viewer, other, link.target)
    check("row 87 F | P', P hidden beside: P' moves, the hidden P stays, P' "
          "has the keyboard, the pair stays selected",
          ran and abs(other.y - top) < 0.5 and view.y == tab_at
          and WIN.active_view().id() == other.id()
          and selected(WIN) == {0: sorted([f.id(), other.id()])},
          repr((ran, other.y, top, view.y, tab_at,
                WIN.active_view().id(), other.id(), selected(WIN))))


@row(88)
def _():
    # The fallback, kept as master (call C2): a point no view on screen
    # holds is read in the front view. Never seen in the editor; a plant:
    # the point below every pane, the front PDF P having a link at that
    # layout point below its viewport, which P follows, as on master.
    # Revert: no fallback (no holder, nothing runs).
    path = copy_of("lf none.pdf")
    view, viewer = open_tab(path)
    select(WIN, view)
    WIN.focus_view(view)
    link = a_link(viewer)
    x, y = link_point(viewer, link)
    view.y = y - 950.0                  # the link 950 px down: below the 900 px pane
    event = {"x": x, "y": y - view.y, "button": 1, "modifier_keys": {}}
    held = P.PdfPanePageClickCommand(view).clicked(event)
    ran = press_in(view, event)
    check("row 88 a point no pane holds: read in the front view, as master "
          "(call C2)",
          held is None and ran and at_target(viewer, view, link.target),
          repr((held, ran, view.y, viewer.layout.page_top(link.target))))


@row(89)
def _():
    # P | Q, two PDFs in one group, Q focused: a link in P. Master gave the
    # focus only, and left Q's press flag set. Revert: master's candidates.
    view, viewer = open_tab(copy_of("lf p.pdf"))
    q, qv = open_tab(copy_of("lf q.pdf"))
    view.left, q.left = 0.0, 840.0
    select(WIN, view, q)
    WIN.active = None
    WIN.focus_view(q)
    link = a_link(viewer)
    x, y = link_point(viewer, link)
    q_at = q.y
    ran = press_in(view, tab_event(view, x, y))
    check("row 89 P | Q, Q focused: P follows on the first press, Q stays, P "
          "has the keyboard, the pair stays selected, Q's press flag not left set",
          ran and at_target(viewer, view, link.target) and q.y == q_at
          and WIN.active_view().id() == view.id()
          and selected(WIN) == {0: sorted([view.id(), q.id()])}
          and not qv._press_focused,
          repr((ran, view.y, q.y, q_at, WIN.active_view().id(), view.id(),
                selected(WIN), qv._press_focused)))


@row(90)
def _():
    # Three sheets F | P | P' in one group, F focused: a link in P' (the
    # third pane). Then the control, P' focused; then a press off any link
    # in P. Reverts: master's candidates; the press read and focused in the
    # tab.
    path, view, viewer, other = cloned("lf three.pdf")
    f = text_tab(os.path.join(folder(), "F.txt"), "text\n")
    f.left, view.left, other.left, other.group = 0.0, 840.0, 1680.0, 0
    select(WIN, f, view, other)
    WIN.active = None
    WIN.focus_view(f)
    link = a_link(viewer)
    x, y = link_point(viewer, link)
    view.y = y - 50.0                   # P shows the same link at the same height
    event = clone_event(viewer, other, link)
    tab_at = view.y
    ran = press_in(other, event)
    top = image_top(viewer, other, link.target)
    all_three = {0: sorted([f.id(), view.id(), other.id()])}
    check("row 90 F | P | P', F focused: P' moves, P stays, P' has the "
          "keyboard, all three stay selected",
          ran and abs(other.y - top) < 0.5 and view.y == tab_at
          and WIN.active_view().id() == other.id() and selected(WIN) == all_three,
          repr((ran, other.y, top, view.y, tab_at,
                WIN.active_view().id(), other.id(), selected(WIN))))
    # The control: the link in the focused P', as master.
    event = clone_event(viewer, other, link)
    WIN.focus_view(other)
    ran = press_in(other, event)
    check("row 90 control: the link in the focused P' follows there, as master",
          ran and abs(other.y - top) < 0.5 and view.y == tab_at
          and WIN.active_view().id() == other.id(), repr((ran, other.y)))
    # A press on paper with no link (an anchor that is no link, e.g. a
    # mark), in P while P' is focused: P takes the keyboard, nothing moves.
    other_at = other.y
    blank = {"x": view.left + viewer.paper_left() + 2.0, "y": 450.0, "button": 1,
             "modifier_keys": {}}
    ran = press_in(view, blank)
    check("row 90 a press off any link in P: P takes the keyboard, nothing "
          "moves, all three stay selected",
          ran and view.y == tab_at and other.y == other_at
          and WIN.active_view().id() == view.id() and selected(WIN) == all_three,
          repr((ran, view.y, other.y, WIN.active_view().id(), selected(WIN))))


@row(91)
def _():
    # The clone in ANOTHER window: P in WIN, P' alone in a second window at
    # the same pane geometry; the command runs in that window's front view
    # (the inferred answer to RQ-W; passes on master too). P' follows, P
    # stays. Revert: the press read and focused in the tab.
    path, view, viewer, other_here = cloned("lf windows.pdf")
    other_here.valid = False            # not the one under test
    WIN.views_.remove(other_here)
    w2 = Win()
    other = View(view.buf, w2)
    L.on_activated(other)
    L.on_clone(other)
    select(w2, other)
    w2.active = None
    w2.focus_view(other)
    run_for(500)
    link = a_link(viewer)
    x, y = link_point(viewer, link)
    view.y = y - 50.0
    event = clone_event(viewer, other, link)
    tab_at = view.y
    ran = press_in(other, event)
    top = image_top(viewer, other, link.target)
    check("row 91 P' in another window: P' moves, P stays",
          ran and abs(other.y - top) < 0.5 and view.y == tab_at,
          repr((ran, other.y, top, view.y, tab_at)))


# ----------------------------------------------- batch1 item 4: fit in a clone
# Rows 92+ (design batch1/design.md section 4, its rows "85 (a)-(i)": another
# branch, links-fix, numbers rows 85-91). The model's view has no x: a plant
# gives it one, NOT clamped (Sublime does not clamp x, viewer.SIDE_SLACK), and
# a height of its own, for this row only.


@contextlib.contextmanager
def across():
    """The model's View with an x and a height of its own (fitx_probe's
    plant, the attack's): restored at the end of the row."""
    saved = {name: View.__dict__.get(name) for name in (
        "x", "height_px", "viewport_position", "set_viewport_position",
        "viewport_extent")}

    def set_viewport_position(self, p, animate=True):
        self.x, self.y = float(p[0]), p[1]

    View.x = 0.0
    View.height_px = 900.0
    View.viewport_position = lambda self: (self.x, self.y)
    View.set_viewport_position = set_viewport_position
    View.viewport_extent = lambda self: (self.width_px, self.height_px)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                delattr(View, name)
            else:
                setattr(View, name, value)


MARGIN = 28.0                   # horizontal_margin's default
# Inline pages: the layout runs em + 5 past the paper (rig RI-4), at the
# fakes' em of 8.25 (the shield's Consolas 11).
EXTRA = 8.25 + 5


def as_centred_as_allowed(left, right):
    """Is the page centred in the view -- or, where centring needs more
    sideways travel than Sublime allows, as far toward it as it does: the
    page whole, its right margin exactly what Sublime lets the view travel
    past the layout (em + 5 after the paper, RI-4, plus SIDE_SLACK, rig item
    11)? From the margins alone, not from fit_x's formula (the review's F3:
    a copy of the formula agrees with any drift it keeps)."""
    if abs(left - right) <= 1.0:
        return True
    return left > right > 0 and abs(right - (EXTRA + V.SIDE_SLACK)) <= 0.5


def room(width):
    """The fit page's width in a view `width` wide (fit_box: inline pages,
    the viewport less the host line's reserve and a side each way)."""
    left, right, side = V.fit_box(width, 8.25, MARGIN)
    return right - left - 2 * side


def on_screen(viewer, view):
    """(left, right): px of background left and right of the page in
    `view`, from PdfPane's own pad and width."""
    width = viewer.layout.page_size(0)[0]
    left = viewer.paper_left() - view.x
    return left, view.viewport_extent()[0] - (left + width)


def fitted_x(viewer, view):
    """F-1's x for a page that fits `view`: centred, within SIDE_SLACK."""
    width = viewer.layout.page_size(0)[0]
    vw = view.viewport_extent()[0]
    pad = viewer.paper_left()
    return max(0.0, min(pad - (vw - width) / 2.0,
                        pad + width + EXTRA - vw + V.SIDE_SLACK))


def kept_x(viewer, view, h_anchor):
    """Today's x from an h_anchor (restore_anchor's own arithmetic): the
    same point across the page, at the new width."""
    vw = view.viewport_extent()[0]
    want = h_anchor * float(viewer.width) + viewer.paper_left() - vw / 2.0
    return max(0.0, min(want, max(0.0, viewer.width + viewer.paper_left() - vw)))


def fit_in(view, mode="width", factor=None):
    """His key in `view`: ctrl+0 (a fit) or ctrl+=/- (a factor), the view
    focused as the key leaves it."""
    WIN.focus_view(view)
    if factor is not None:
        P.PdfPaneZoomCommand(view).run(None, factor=factor)
    else:
        P.PdfPaneZoomCommand(view).run(None, fit=mode)
    run_for(300)


def two_wide(name, tab=845.0, clone=463.0, height=900.0):
    """NO-CLONE3's shape: a tab 845 px wide and its clone, narrowed alone."""
    path, view, viewer, other = cloned(name)
    view.width_px = other.width_px = tab
    viewer.refit()
    run_for(300)
    other.width_px, other.height_px = clone, height
    return path, view, viewer, other


@row(92)
def _():
    # Batch1 item 4 (F-1, F-2, F-3): a page that fits a narrower clone is
    # centred in it, with the tab's margins; a wider page keeps his point;
    # the tab is untouched. The design's rows 85 (a)-(i), lettered as there.
    with across():
        # (a), (b): Fit width in the clone, NO-CLONE3's shape.
        path, view, viewer, other = two_wide("fit a.pdf")
        view.y = viewer.layout.page_top(2) + 100.0
        tab_before = viewer.tab_place.reader_anchor()
        fit_in(other)
        want = room(463.0) / room(845.0)
        width = viewer.layout.page_size(0)[0]
        left, right = on_screen(viewer, other)
        check("row 92 (a) Fit width in a 463 px clone of an 845 px tab: zoom "
              "room(463) / room(845)", abs(viewer.zoom - want) < 1e-9,
              repr((viewer.zoom, want)))
        # Inline pages, his "centred": the tab's pad holds the host's reserve
        # on the left too, so in a clone this narrow centring needs more
        # travel than Sublime allows: the page sits as far toward centred as
        # it does, whole (X-INLINE-CLONE-CENTRE; his call open).
        check("row 92 (a) ... centred, or as near it as Sublime's travel "
              "allows, the page whole", as_centred_as_allowed(left, right),
              "x %.1f, pad %d, width %d, margins %.1f / %.1f"
              % (other.x, viewer.paper_left(), width, left, right))
        check("row 92 (b) ... the tab's x 0 and its anchor kept",
              view.x == 0.0 and viewer.tab_place.reader_anchor()[0]
              == tab_before[0] and abs(viewer.tab_place.reader_anchor()[1]
                                       - tab_before[1]) < 1e-3,
              repr((view.x, tab_before, viewer.tab_place.reader_anchor())))

        # (d): zoomed past fit (the page wider than the clone), then his own
        # sideways move, then another zoom: his point across the page kept.
        here = viewer.place(other)
        fit_in(other, factor=1.25)
        other.x = 40.0                  # his wheel, sideways
        h_anchor = here._h_anchor_from()
        fit_in(other, factor=1.25)
        width = viewer.layout.page_size(0)[0]
        expected = kept_x(viewer, other, h_anchor)
        check("row 92 (d) zoomed past fit (page %d > 463): his point across "
              "the page kept, as today" % width,
              width > 463 and abs(other.x - expected) < 0.5
              and abs(other.x - fitted_x(viewer, other)) > 5.0,
              "x %.1f, kept %.1f, centred %.1f" % (
                  other.x, expected, fitted_x(viewer, other)))
        check("row 92 (d) ... the tab's x 0", view.x == 0.0, repr(view.x))

        # (e): ctrl+- until the page fits again: centred.
        for _ in range(4):
            if viewer.layout.page_size(0)[0] <= 463:
                break
            fit_in(other, factor=1 / 1.25)
        width = viewer.layout.page_size(0)[0]
        left, right = on_screen(viewer, other)
        check("row 92 (e) ctrl+- until the page fits: centred, whole",
              width <= 463 and abs(other.x - fitted_x(viewer, other)) < 0.5
              and abs(left - right) <= 1.0 and left >= 0,
              "x %.1f, width %d, margins %.1f / %.1f"
              % (other.x, width, left, right))

        # (c): a page narrower than the clone by more than 34 px (Fit page
        # in a short clone, its height fit the smaller): the furthest x
        # Sublime allows, the page 17 px from the right edge, whole.
        fresh()
        path, view, viewer, other = two_wide("fit c.pdf", height=500.0)
        fit_in(other, "page")
        width = viewer.layout.page_size(0)[0]
        cap = viewer.paper_left() + width + EXTRA - 463.0 + V.SIDE_SLACK
        left, right = on_screen(viewer, other)
        check("row 92 (c) a page %d px narrower than the clone: x = "
              "paper_left + width + em + 5 - vw + 17, the page whole"
              % (463 - width),
              463 - width > 34 and abs(other.x - cap) < 0.5 and left >= 0
              and abs(right - (V.SIDE_SLACK + EXTRA)) < 0.5,
              "x %.1f, cap %.1f, margins %.1f / %.1f"
              % (other.x, cap, left, right))
        check("row 92 (c) ... the tab's x 0", view.x == 0.0, repr(view.x))

        # (f): Fit page in a tall narrower clone, its height fit above its
        # width fit: the width fit, centred (F-2).
        fresh()
        path, view, viewer, other = two_wide("fit f.pdf", height=2000.0)
        fit_in(other, "page")
        want = room(463.0) / room(845.0)
        left, right = on_screen(viewer, other)
        check("row 92 (f) Fit page in a tall 463 px clone: the clone's width "
              "fit, centred as far as allowed", abs(viewer.zoom - want) < 1e-9
              and as_centred_as_allowed(left, right),
              "zoom %.4f, want %.4f, margins %.1f / %.1f"
              % (viewer.zoom, want, left, right))

        # (g): Fit page in a WIDER clone (1200 x 2000; attack fitx C): never
        # past the tab's fit, so the tab is not cut.
        fresh()
        path, view, viewer, other = two_wide("fit g.pdf", clone=1200.0,
                                             height=2000.0)
        fit_in(view)
        fit_in(other, "page")
        width = viewer.layout.page_size(0)[0]
        check("row 92 (g) Fit page in a wider 1200 x 2000 clone: zoom <= 1.0, "
              "the tab's page within its fit width, its x 0",
              viewer.zoom <= 1.0 + 1e-9 and width <= room(845.0)
              and view.x == 0.0,
              "zoom %.4f, width %d, tab x %.1f" % (viewer.zoom, width, view.x))

        # (h): a second clone. Fit width in the first: every clone whose
        # page fits it is placed by F-1, one it does not fit keeps its point.
        for first, second in ((463.0, 600.0), (600.0, 463.0)):
            fresh()
            path, view, viewer, other = two_wide("fit h %d.pdf" % first,
                                                 clone=first)
            third = clone(view)
            L.on_activated(third)
            L.on_clone(third)
            third.width_px, third.height_px = second, 900.0
            WIN.focus_view(view)
            run_for(500)                # the poll: its place
            third.x = 30.0
            h_anchor = viewer.place(third)._h_anchor_from()
            fit_in(other)
            width = viewer.layout.page_size(0)[0]
            if width <= second:
                ok = abs(third.x - fitted_x(viewer, third)) < 0.5
                what = "F-1's x %.1f" % fitted_x(viewer, third)
            else:
                ok = abs(third.x - kept_x(viewer, third, h_anchor)) < 0.5
                what = "its point, %.1f" % kept_x(viewer, third, h_anchor)
            check("row 92 (h) Fit width in a %d px clone, a second clone %d "
                  "px: %s" % (first, second, "placed by F-1"
                              if width <= second else "its point kept"),
                  ok and abs(other.x - fitted_x(viewer, other)) < 0.5
                  and view.x == 0.0,
                  "second x %.1f, want %s; first x %.1f" % (
                      third.x, what, other.x))

        # (i): a hot-exit restore (RIG-4 (3)): the tab and its clone come
        # back with the fitted zoom and the clone's own page, the clone at
        # x 0; _loaded places it, centred. (i') on p. 1 and (i'') with no
        # stored page, which set_viewport_y never places: the x-only
        # placement, its y untouched.
        for arm, page in (("i", 3), ("i'", 1), ("i''", None)):
            fresh()
            path = copy_of("fit %s.pdf" % len(arm))
            view, viewer = open_tab(path, loaded=False)
            view.width_px = 845.0
            view.settings().set("pdf_pane_zoom",
                                room(463.0) / room(845.0))
            other = clone(view)
            other.width_px = 463.0
            if page is not None:
                other.settings().set("pdf_pane_page", page)
            WIN.focus_view(view)
            wait_for(lambda: viewer.layout is not None)
            placed = viewer.place(other)
            at_load = (other.x, other.y, placed.owed)
            run_for(1500)
            left, right = on_screen(viewer, other)
            if page == 3:
                written = placed.owed is None and at_load[1] > 0
            else:
                written = at_load[1] == 0.0 and at_load[2] is None \
                    and abs(at_load[0] - fitted_x(viewer, other)) < 0.5
            check("row 92 (%s) a restart with a fitted clone %s: the load "
                  "places it centred as far as allowed" % (arm, "on p. %d" % page if page
                                         else "with no stored page"),
                  written and placed.laid
                  and as_centred_as_allowed(left, right)
                  and viewer.clone_range(other)[0] == (page or 1) - 1,
                  "at the load (x, y, owed) %r, x %.1f, margins %.1f / %.1f, "
                  "page %s" % (at_load, other.x, left, right,
                               viewer.clone_range(other)[0]))
            check("row 92 (%s) ... the tab's x 0" % arm, view.x == 0.0,
                  repr(view.x))


# ------------------------------------------------- the take-over (rows 93-109)
# ~/.claude-scratch/pdfpane/takeover/design.md rev 2, section 5: a PDF opened
# natively is taken over at its first tick, before Sublime reads it: the
# loading view closed, PdfPane's own tab opened in its place.


def taken_shape(label, path, tab, native, before, keyboard):
    """Row 93's checks of one take: the loading view closed at the tick,
    scratch first, no replace anywhere, no declined mark (R4); a new_file
    tab keyed for the path at its group and index, the held selection with
    the new sheet in the old one's place, the keyboard on `keyboard`."""
    closes = [call for call in CALLS if call[0] == "close"]
    check("row 93 %s: closed at the tick, while loading, scratch first"
          % label, closes[:1] == [("close", native.id(), True)]
          and CALLS[:1] == [("scratch", True)]
          and CALLS.index(("scratch", True)) < CALLS.index(closes[0]),
          repr(CALLS[:3]))
    check("row 93 %s: no replace in the closed view, no blank anywhere, no "
          "declined mark (R4)" % label,
          native.id() not in REPLACED
          and not any(call[0] == "replace" and call[1] == ""
                                   for call in CALLS)
          and not native.settings().get("pdf_pane_declined"),
          repr(REPLACED))
    check("row 93 %s: a new_file tab, keyed for the path, at the view's "
          "group and index" % label, tab is not native
          and "new_file" in WINDOW_CALLS
          and tab.settings().get("pdf_pane_path") == path
          and WIN.get_view_index(tab) == before["place"],
          repr((WIN.get_view_index(tab), before["place"])))
    want = {group: sorted(tab.id() if each == native.id() else each
                          for each in ids)
            for group, ids in before["selected"].items()}
    check("row 93 %s: the held selection, the new sheet in the old one's "
          "place" % label, selected(WIN) == want,
          repr((selected(WIN), want)))
    check("row 93 %s: the keyboard where it was" % label,
          WIN.active is keyboard and KEYBOARD[0] is keyboard,
          repr((WIN.active and WIN.active.id(), keyboard.id())))


@row(93)
def _():
    # Every opens() arm (tk-ev x3; tk-proto): taken at the tick. Reverts: (a)
    # the on_new_buffer hook out -- the fallback takes it at on_load, the
    # close not while loading; (b) the take back to the blank: de8d87c.
    for arm in ALL_ARMS:
        fresh()
        path, tab, state = opens("take %s.pdf" % arm.replace(">", "")
                                 .replace("|", " ").replace("+", " "), arm)
        native, before = NATIVE[-1], BEFORE_TICK[-1]
        keyboard = before["anchor"] if arm == "a shift+click above" else tab
        taken_shape(arm, path, tab, native, before, keyboard)
        ok = wait_for(lambda: loaded(tab))
        run_for(500)
        check("row 93 %s: one Viewer, on the new tab; the closed view never "
              "keyed" % arm, ok and STARTS == [tab.id()]
              and V.for_view(native) is None
              and not native.settings().get("pdf_pane_path"),
              repr((STARTS, tab.id())))


@row(94)
def _():
    # The fallback (2.1 (2)): the read ends before the tick -- closed inside
    # on_load, the same place and selection, no replace. Revert:
    # open_natively takes nothing (the fallback out).
    for arm in ("a click", "a shift+click above"):
        fresh()
        path, tab, state = opens("fallback %s.pdf" % arm[2:7], arm,
                                 early=False)
        native, before = NATIVE[-1], BEFORE_TICK[-1]
        closes = [call for call in CALLS if call[0] == "close"]
        check("row 94 %s: the read first: taken at on_load, closed there "
              "(not loading)" % arm, closes == [("close", native.id(), False)]
              and tab is not native and state["taken"], repr(CALLS[:3]))
        want = {group: sorted(tab.id() if each == native.id() else each
                              for each in ids)
                for group, ids in before["selected"].items()}
        keyboard = before["anchor"] if arm.endswith("above") else tab
        check("row 94 %s: its place, its selection, the keyboard, no replace"
              % arm, WIN.get_view_index(tab) == before["place"]
              and selected(WIN) == want and WIN.active is keyboard
              and native.id() not in REPLACED,
              repr((selected(WIN), want, REPLACED)))
        ok = wait_for(lambda: loaded(tab))
        run_for(300)
        check("row 94 %s: one Viewer, on the new tab" % arm,
              ok and STARTS == [tab.id()], repr(STARTS))


@row(95)
def _():
    # P-STOP's two arms: a small file's read still ends on the closed view
    # (window None, not in views()): nothing changes -- one new tab, one
    # Viewer, no second close; a large file's close stops its read: no
    # on_load at all. Revert: rule 1's live() and taken test out (with the
    # scratch flag both refuse it: see its note).
    fresh()
    loads = []
    real_load = L.on_load
    L.on_load = lambda view: loads.append((view.id(), view.window())) \
        or real_load(view)
    try:
        path, tab, state = opens("stop small.pdf")
        native = NATIVE[-1]
        ok = wait_for(lambda: loaded(tab))
        run_for(500)
    finally:
        L.on_load = real_load
    check("row 95 the plant: the closed view's late on_load came, window "
          "None", loads == [(native.id(), None)] and not V.live(native),
          repr(loads))
    check("row 95 small: one tab, one Viewer, one close, the closed view "
          "left as it was", ok and len(tabs_of(path)) == 1
          and STARTS == [tab.id()]
          and [c for c in CALLS if c[0] == "close"] == [
              ("close", native.id(), True)]
          and not native.settings().get("pdf_pane_path"),
          repr((STARTS, [c for c in CALLS if c[0] == "close"])))

    fresh()
    loads = []
    L.on_load = lambda view: loads.append(view.id()) or real_load(view)
    try:
        path, tab, state = opens("stop big.pdf", big=True)
        ok = wait_for(lambda: loaded(tab))
        run_for(500)
    finally:
        L.on_load = real_load
    check("row 95 big: the close stopped the read: no on_load; one tab",
          ok and not loads and len(tabs_of(path)) == 1
          and STARTS == [tab.id()], repr(loads))


@row(96)
def _():
    # Guard: to_sublime and Open as Text reopen with open_file, whose
    # on_new_buffer and activation come inside the call (P-NB, P-ACT): the
    # reopened view, declined after open_file returns, reads on and is never
    # taken. Revert: the take inside on_new_buffer (red: the view has no
    # window there).
    fresh()
    path = copy_of("as text.pdf")
    keyed, viewer = open_tab(path)
    WIN.active = keyed
    text_entry(files=[path])
    run_for(300)
    back = text_given_back(path)
    check("row 96 Open as Text on a tab: Sublime's view, declined, read, "
          "never taken", back is not None and back.size() > 0
          and keyed.closed and len(tabs_of(path)) == 0
          and V.for_view(back) is None, repr(back))
    fresh()
    path = copy_of("as text none.pdf")
    text_entry(files=[path])
    run_for(300)
    back = text_given_back(path)
    check("row 96 Open as Text with no view: the same", back is not None
          and back.size() > 0 and not tabs_of(path), repr(back))
    fresh()
    BACKEND.geometry_fails = True
    path, tab, state = opens("given back.pdf")
    wait_for(lambda: OPENED, 10)
    BACKEND.geometry_fails = False
    run_for(300)
    back = text_given_back(path)
    check("row 96 a failed load's give back: declined, read, never taken",
          back is not None and back.size() > 0 and not tabs_of(path)
          and OPENED == [path], repr((OPENED, back)))


def asks_focus():
    return V.ASKS.focus


@row(97)
def _():
    # Goto Anything (2.1 (3)): the tick marks the transient preview (placed
    # by window and sheet; its index -1); Enter while it reads takes it at
    # the promotion, mid-read; Enter after its read takes it; Escape leaves
    # nothing; after a promotion take ASKS.focus and findui's record name the
    # new tab. Reverts: (a) no mark at the tick; (b) "placed" as index >= 0;
    # (c) no return after preview_made_tab.
    fresh()
    goto_up()
    check("row 97 the overlay's widget activation still reaches the hook's "
          "end (only a take returns early)",
          P.findui._FOCUS.get(WIN.id()) in ("other", "foreign"),
          repr(P.findui._FOCUS.get(WIN.id())))
    path, view = goto_preview("goto fast.pdf")
    check("row 97 the plant: a transient preview's index is -1, still "
          "loading", WIN.get_view_index(view)[1] == -1 and view.is_loading())
    check("row 97 its tick: marked, nothing else",
          view.settings().get("pdf_pane_previewed") and not CALLS
          and "new_file" not in WINDOW_CALLS, repr(CALLS[:2]))
    place = WIN.get_view_index(view)[0]
    goto_enter(view)
    tab = tabs_of(path)[0] if tabs_of(path) else view
    check("row 97 Enter while it reads: taken at the promotion, mid-read",
          [c for c in CALLS if c[0] == "close"] == [
              ("close", view.id(), True)]
          and tab is not view and WIN.get_view_index(tab)[0] == place
          and view.id() not in REPLACED, repr(CALLS[:3]))
    check("row 97 after the promotion take: ASKS.focus and findui's record "
          "name the new tab", asks_focus() == tab.id()
          and P.findui._ACTIVE.get(WIN.id()) == tab.id(),
          repr((asks_focus(), P.findui._ACTIVE.get(WIN.id()), tab.id())))
    goto_read(view)
    ok = wait_for(lambda: loaded(tab))
    run_for(300)
    check("row 97 Enter while it reads: one Viewer, on the new tab",
          ok and STARTS == [tab.id()], repr(STARTS))

    fresh()
    goto_up()
    path, view = goto_row("goto slow.pdf")
    check("row 97 its read over: still a preview, marked, untouched",
          view.transient and view.size() > 0
          and view.settings().get("pdf_pane_previewed")
          and not [c for c in CALLS if c[0] == "close"])
    goto_enter(view)
    tab = tabs_of(path)[0] if tabs_of(path) else view
    ok = wait_for(lambda: loaded(tab))
    run_for(300)
    check("row 97 Enter after its read: taken, one Viewer, on the new tab",
          view.closed and tab is not view and ok and STARTS == [tab.id()]
          and view.id() not in REPLACED, repr((view.closed, STARTS, tab.id(), REPLACED,
                                  [c for c in CALLS if c[0] == "close"])))

    fresh()
    goto_up()
    path, view = goto_preview("goto escape.pdf")
    goto_leaves(view)
    L.on_deactivated(GOTO_WIDGET[0])
    goto_read(view)
    run_for(300)
    check("row 97 Escape: nothing left, nothing taken",
          not [v for v in WIN.views_ if v.valid and not v.closed]
          and not STARTS and "new_file" not in WINDOW_CALLS, repr(STARTS))


@row(98)
def _():
    # Guard: a clone made while it reads (New View into File, its on_clone
    # before tick 1, MEASURED): a shared buffer is never taken, and both
    # views get their on_load. Revert: the shared test out.
    fresh()
    clones = []
    path, tab, state = opens(
        "shared.pdf", "File > Open",
        before_tick=lambda view: clones.append(clone(view)))
    native, other = NATIVE[-1], clones[0]
    if other.buf.loading:
        read_ends(other, other.buf.text)
    L.on_load(other)
    sublime.drain()
    run_for(300)
    check("row 98 a clone made while it reads: both views Sublime's, read, "
          "nothing closed, no tab", not native.closed and not other.closed
          and not tabs_of(path) and native.size() > 0
          and "new_file" not in WINDOW_CALLS and not STARTS,
          repr((native.closed, other.closed, WINDOW_CALLS)))


@row(99)
def _():
    # Another window holds the PDF's tab (rule 7): this window's loading view
    # closes at its tick, that tab focused, no second tab. Revert: rule 7 on
    # the read path only.
    fresh()
    second = Win()
    path = copy_of("held elsewhere.pdf")
    there, viewer = open_tab(path, win=second)
    _bring_to_front(WIN)
    del WINDOW_CALLS[:], CALLS[:]
    second.active = None
    opened, tab, state = opens("held elsewhere.pdf", path=path)
    native = NATIVE[-1]
    check("row 99 another window's tab: this view closed at its tick, while "
          "loading; that tab focused; no new tab",
          [c for c in CALLS if c[0] == "close"] == [
              ("close", native.id(), True)]
          and "new_file" not in WINDOW_CALLS and second.active is there
          and V.for_view(there) is viewer and STARTS == [there.id()],
          repr((CALLS[:3], WINDOW_CALLS)))
    sublime._windows.remove(second)
    second.views_[:] = []


@row(100)
def _():
    # Open in PdfPane on a declined, read view (_open_named): locked, the
    # unlock's password; a new tab at the view's place, the keyboard on it,
    # the view closed. Revert: the entry opens beside instead of taking.
    fresh()
    tab("left.txt")
    source = encrypted("entry locked source.pdf")
    path = os.path.join(folder(), "entry locked.pdf")
    shutil.copy(source, path)
    view = sublime_holds(path)
    view.settings().set("pdf_pane_declined", True)
    tab("right.txt")
    WIN.active = view
    select(WIN, view)
    place = WIN.get_view_index(view)
    entry(files=[path])
    wait_for(lambda: PANELS.up is not None, 10)
    PANELS.answer(PASSWORD)
    ok = wait_for(lambda: tabs_of(path) and loaded(tabs_of(path)[0]), 20)
    run_for(500)
    tabs = tabs_of(path)
    new = tabs[0] if tabs else None
    check("row 100 the entry: a new tab at the view's place, the keyboard "
          "on it, the view closed, the password given", ok and new is not None
          and new is not view and view.closed
          and WIN.get_view_index(new) == place and WIN.active is new
          and V.for_view(new).password == PASSWORD
          and view.id() not in REPLACED,
          repr((place, new and WIN.get_view_index(new), view.closed,
                WIN.active and WIN.active.id(), new and new.id(), REPLACED,
                new and V.for_view(new).password)))


@row(101)
def _():
    # Guard: a location answered with no renderer: the view is left reading
    # at its tick; at its on_load today's report and offer, once. Revert:
    # take it anyway.
    fresh()
    saved = V._backend, V._backend_error, V._discovery_started, \
        P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, "none here", True
    P._offered_disable = False
    try:
        path, view, state = opens("no renderer.pdf")
        check("row 101 no renderer: left reading at its tick, read whole, "
              "Sublime's", view is NATIVE[-1] and not view.closed
              and view.size() > 0 and not view.settings().get("pdf_pane_path")
              and "new_file" not in WINDOW_CALLS and not OPENED,
              repr((view.closed, WINDOW_CALLS, OPENED)))
        check("row 101 at its on_load: the report and the offer, once",
              P._offered_disable and WIN.quick_up
              and sum("no PDF renderer" in m for m in STATUS) == 1,
              repr(STATUS[-2:]))
    finally:
        V._backend, V._backend_error, V._discovery_started, \
            P._offered_disable = saved


@row(102)
def _():
    # A location not answered yet (the session's first PDF): taken at its
    # tick, the new tab waiting; the answer "none" gives Sublime's view back
    # at that place, declined (_give_back); the report and the offer.
    fresh()
    saved = V._discovery_started, P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, None, True
    P._offered_disable = False
    try:
        tab("left.txt")
        path, new, state = opens("not answered.pdf")
        place = BEFORE_TICK[-1]["place"]
        check("row 102 not answered yet: taken, the new tab waiting",
              state["taken"] and V.for_view(new) is None and not STARTS
              and WIN.get_view_index(new) == place, repr(state))
        V._discovered(None, "none here")
        sublime.drain()
        run_for(300)
        back = text_given_back(path)
        check("row 102 the answer none: Sublime's view back at the place, "
              "declined; the report, the offer", back is not None
              and new.closed and WIN.get_view_index(back) == place
              and OPENED == [path] and P._offered_disable
              and any("no PDF renderer" in m for m in STATUS),
              repr((OPENED, back and WIN.get_view_index(back), place)))
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started, P._offered_disable = saved
    run_for(200)


@row(103)
def _():
    # A locked PDF: the new tab kept, asked in place when in front; Escape
    # keeps it (rows 5/27/33/37/38/42's locked arms ride locked_tab, now the
    # new tab).
    fresh()
    path, view = locked_tab("locked taken")
    native = NATIVE[-1]
    check("row 103 a locked PDF: the new tab kept, locked, its line, no "
          "prompt while out of sight", view is not native and native.closed
          and not view.closed and view.id() in V._locked
          and PANELS.up is None, repr((view.closed, PANELS.shown)))
    activate(view)
    ticks()
    asked = wait_for(lambda: PANELS.up is not None, 10)
    check("row 103 in front: asked in place", asked, repr(PANELS.shown))
    PANELS.cancel()
    sublime.drain()
    check("row 103 Escape keeps the new tab", not view.closed
          and view.settings().get("pdf_pane_path") == path and not OPENED,
          repr(OPENED))


def keyed_read(name, marks=0, dirty=False):
    """A keyed tab Sublime read from the file (the judge's clean case): the
    PDF's bytes, clean, its keys -- a restart's, a project's that was not
    scratch (tk-ev project-reopen). (path, view)."""
    path = copy_of(name)
    view = sublime_restored(path, marks=marks, dirty=dirty)
    return path, view


@row(104)
def _():
    # 2.4: a keyed tab Sublime read from the file, at its on_load: the
    # judge's verdict, then the take with its keys; no replace of the bytes.
    # Each gate keeps it attached in place: stuck, saving, tried (kept), a
    # marked tab (KEPT_TEXT), and one with a clone (not alone); the keys
    # (page, zoom, identity) and a generation carry reach the new tab (F5).
    # Reverts: the keyed take out; each gate out in turn; the keys and the
    # carry not moved.
    fresh()
    tab("left.txt")
    path, view = keyed_read("keyed clean.pdf")
    tab("right.txt")
    select(WIN, view)
    WIN.active = view
    place = WIN.get_view_index(view)
    V._carried[view.id()] = {"path": path, "query": "carried word",
                             "flags": None}
    identity = savenet.identity_text(savenet.identity(os.stat(path)))
    view.settings().set("pdf_pane_page", 3)
    view.settings().set("pdf_pane_zoom", 1.75)
    view.settings().set("pdf_pane_identity", identity)
    L.on_load(view)
    tabs = tabs_of(path)
    new = tabs[0] if tabs else view
    keys = tuple(new.settings().get(key) for key in (
        "pdf_pane_page", "pdf_pane_zoom", "pdf_pane_identity"))
    check("row 104 the keyed take carries its keys: page, zoom and identity "
          "on the new tab (review row 207)", new is not view
          and keys == (3, 1.75, identity), repr((new is view, keys)))
    sublime.drain()
    ok = wait_for(lambda: loaded(new))
    run_for(500)
    check("row 104 a keyed tab of the bytes: taken with its keys, at its "
          "place, the keyboard on it; no replace in the old view",
          new is not view and view.closed and ok
          and WIN.get_view_index(new) == place and WIN.active is new
          and view.id() not in REPLACED and STARTS == [new.id()],
          repr((view.closed, STARTS, REPLACED)))
    viewer = V.for_view(new)
    check("row 104 the generation carry reached the new tab (F5)",
          viewer is not None and viewer.last_query == "carried word",
          repr(viewer and viewer.last_query))

    def stays(label, view, before=None):
        if before is not None:
            before()
        L.on_load(view)
        sublime.drain()
        run_for(300)
        check("row 104 %s: attached in place as today, not taken" % label,
              not view.closed and "new_file" not in WINDOW_CALLS
              and len(tabs_of(view.file_name() or "")) <= 1,
              repr((view.closed, WINDOW_CALLS)))

    fresh()
    path, view = keyed_read("keyed pair.pdf")
    other = clone(view)
    stays("a tab with a Split View clone (not alone; review row 203)", view)
    check("row 104 its clone stays too", not other.closed)

    fresh()
    path, view = keyed_read("keyed stuck.pdf")
    real_stuck = V.stuck
    V.stuck = lambda other: other.id() == view.id() or real_stuck(other)
    try:
        stays("a stuck tab", view)
    finally:
        V.stuck = real_stuck

    fresh()
    path, view = keyed_read("keyed saving.pdf")
    real_saving = V.saving
    V.saving = lambda other: other.id() == view.id() or real_saving(other)
    try:
        stays("a tab being saved", view)
    finally:
        V.saving = real_saving

    fresh()
    path, view = keyed_read("keyed tried.pdf")
    V._tried.add(view.id())
    stays("a kept (tried) tab", view)

    fresh()
    path, view = keyed_read("keyed marked.pdf", marks=1)
    V.seen(view)                        # a kept tab's re-read: not judged
    stays("a marked tab (its bytes made KEPT_TEXT)", view)
    check("row 104 the marked tab keeps its mark and reads dirty",
          unwritten(view) == 1 and view.is_dirty(), repr(unwritten(view)))


@row(105)
def _():
    # Guard, P-WS: a project's scratch PdfPane tab comes back from the
    # workspace's own copy: never taken at its tick, attached in place at
    # its on_load. And a keyed tab NOT scratch (tk-ev project-reopen) is
    # never taken at its tick either; its on_load (the bytes) is 2.4's.
    # Revert: keyed views taken at the tick.
    fresh()
    path = copy_of("project tab.pdf")
    view = workspace_tab(path)
    sublime.drain()                     # the tick
    check("row 105 P-WS at its tick: keyed, loading, left alone",
          not view.closed and view.is_loading() and not CALLS)
    run_for(20)
    ok = wait_for(lambda: loaded(view), 3)
    run_for(300)
    check("row 105 P-WS: attached in place (its Viewer), never closed",
          not view.closed and V.for_view(view) is not None
          and not [c for c in CALLS if c[0] == "close"]
          and "new_file" not in WINDOW_CALLS, repr((STARTS, ok)))

    fresh()
    path = copy_of("project fake.pdf")
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    view = View(buf, WIN)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    born(view)
    sublime.drain()
    check("row 105 a keyed tab not scratch, loading: not taken at its tick",
          not view.closed and not [c for c in CALLS if c[0] == "close"],
          repr(CALLS[:2]))
    read_ends(view, as_text_form(read(path)))
    L.on_load(view)
    sublime.drain()
    tabs = tabs_of(path)
    check("row 105 its on_load (the bytes, clean): 2.4's take",
          view.closed and len(tabs) == 1 and tabs[0] is not view,
          repr((view.closed, len(tabs))))
    if tabs:
        wait_for(lambda: loaded(tabs[0]))
    run_for(300)


def project_copy(name, route, typed="his edit, nowhere on disk"):
    """Rule 5's plants (tk-ws, MEASURED once per route): a dirty unkeyed
    view of a PDF a workspace brings back. At on_new_buffer it reads clean;
    at its tick, still loading, dirty; through on_load dirty, its typed
    text intact. open_project_or_workspace and
    open_recent_project_or_workspace bracket its on_new_buffer; Quick
    Switch (prompt_select_workspace) does not."""
    path = copy_of(name)
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    view = View(buf, WIN)
    bracketed = route != "prompt_select_workspace"
    if bracketed:
        L.on_window_command(WIN, route, {})
    born(view)
    if bracketed:
        L.on_post_window_command(WIN, route, {})
    else:
        L.on_window_command(WIN, route, {})
        L.on_post_window_command(WIN, route, {})
    buf.text, buf.modified = typed, True    # dirty at the tick
    sublime.drain()                         # the tick
    return path, view


@row(106)
def _():
    # Guard, rule 5 (tk-ws): a dirty unkeyed workspace copy reads clean at
    # on_new_buffer, dirty at its tick. The bracketed routes wait for
    # on_load and are left (dirty); Quick Switch's copy is left at its tick
    # by the dirty test; a clean read copy is taken at its on_load; nothing
    # typed is lost. Reverts: (a) the dirty test out of the tick -> Quick
    # Switch's arm closes it; (b) the bracket dropped -> the bracketed arms
    # still green (the dirty test).
    typed = "his edit, nowhere on disk"
    for route in ("open_project_or_workspace",
                  "open_recent_project_or_workspace",
                  "prompt_select_workspace"):
        fresh()
        path, view = project_copy("ws %s.pdf" % route[:12], route, typed)
        check("row 106 %s: at its tick, left (dirty)" % route,
              not view.closed and not [c for c in CALLS if c[0] == "close"],
              repr(CALLS[:2]))
        view.buf.loading = False
        L.on_load(view)
        sublime.drain()
        run_for(300)
        check("row 106 %s: through on_load, Sublime's, his text intact"
              % route, not view.closed and view.buf.text == typed
              and view.is_dirty() and not tabs_of(path),
              repr((view.closed, view.buf.text[:20])))

    fresh()
    path = copy_of("ws clean.pdf")
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    view = View(buf, WIN)
    L.on_window_command(WIN, "open_project_or_workspace", {})
    born(view)
    L.on_post_window_command(WIN, "open_project_or_workspace", {})
    sublime.drain()
    check("row 106 a clean copy in the bracket: not taken at its tick",
          not view.closed, repr(CALLS[:2]))
    read_ends(view, as_text_form(read(path)))
    L.on_load(view)
    sublime.drain()
    tabs = tabs_of(path)
    check("row 106 a clean copy in the bracket: taken at its on_load",
          view.closed and len(tabs) == 1, repr((view.closed, len(tabs))))
    if tabs:
        wait_for(lambda: loaded(tabs[0]))
    run_for(300)


@row(107)
def _():
    # The start over read views, each left on purpose by its REAL route
    # (R-START, the coldstart design rev 2.1 section 8; the rows before it
    # planted unmarked views, which R-START now takes, S10/S14): (a) left
    # at its load with auto-open off (M1); (b) left at its on_load with no
    # renderer answered (M2); (c) Open as Text's Split View clone after its
    # declined original closed (M3); (d) a declined pair's clone surviving
    # its original (M3); (e) a dirty unmarked view; (f) a restored keyed
    # tab. Auto-open ON again, no location answered at the start: none
    # taken, no read, no offer, (e)'s text intact. Reverts: 107a M1 out ->
    # (a) taken; 107b M2 out -> (b) taken (the location is never answered
    # here, so "taken" is the red: the second read and the offer are not
    # modelled); 107c M3 out -> (c), (d) taken; 107d rule 6 skipped at
    # "start" -> (e) closed.
    fresh()
    saved = V._backend, V._backend_error, V._discovery_started
    try:
        V.settings().set("auto_open_pdfs", False)
        _p, left_off, _s = opens("replay off.pdf", "open_file")
        pair_path, pair, _s = opens("replay pair.pdf", "open_file")
        V.settings().erase("auto_open_pdfs")
        survivor = clone_seen(pair)
        pair.close()
        V._backend, V._backend_error, V._discovery_started = \
            None, "none here", True
        _p, no_renderer, _s = opens("replay none.pdf", "open_file")
        V._backend, V._backend_error, V._discovery_started = saved
        _p, declined = plain("replay declined.pdf")
        split = clone_seen(declined)
        declined.close()
        typed = "typed into it, nowhere on disk"
        dirty = sublime_holds(copy_of("replay dirty.pdf"), dirty=True,
                              text=typed)
        keyed_path, keyed = keyed_read("replay keyed.pdf")
        run_for(100)
        views = (left_off, no_renderer, split, survivor, dirty)
        marked = [bool(each.settings().get("pdf_pane_declined"))
                  for each in views]
        del CALLS[:], WINDOW_CALLS[:], OPENED[:]
        STATUS[:] = []

        def unanswered():
            # A fresh host: no location answered yet (R1 (b)).
            V._backend, V._backend_error, V._discovery_started = \
                None, None, True
            P._offered_disable = WIN.quick_up = False   # (b)'s own offer
        started(unanswered)
        check("row 107 the start over views left on purpose: none taken, "
              "no read, no offer, the dirty text intact",
              not [c for c in CALLS if c[0] == "close"]
              and "new_file" not in WINDOW_CALLS and not OPENED
              and not P._offered_disable and not WIN.quick_up
              and all(not each.closed for each in views)
              and not any(each.settings().get("pdf_pane_path")
                          for each in views)
              and dirty.buf.text == typed and not keyed.closed
              and keyed.settings().get("pdf_pane_path") == keyed_path,
              repr((marked, [each.closed for each in views],
                    P._offered_disable, WIN.quick_up, dirty.buf.text[:12],
                    keyed.closed, CALLS[:2], WINDOW_CALLS, OPENED)))
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started = saved[2]
        V.settings().erase("auto_open_pdfs")
    run_for(200)


@row(108)
def _():
    # Guard: no replay at a plugin reload (R2): a read in flight across a
    # reload -- its tick queued by the old generation, which a reload
    # retires -- is taken at its on_load by the new one. No plant replays
    # on_new_buffer at a reload.
    fresh()
    path = copy_of("reload in flight.pdf")
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    view = View(buf, WIN)
    born(view)                          # the old generation posts its tick
    reloaded(108, "vouched", "314")     # ...which runs retired
    check("row 108 the reload: the old tick did nothing, still Sublime's, "
          "loading", not view.closed and view.is_loading()
          and not getattr(P, "_taken", ()), repr(view.closed))
    read_ends(view, as_text_form(read(path)))
    L.on_load(view)
    sublime.drain()
    tabs = tabs_of(path)
    ok = tabs and wait_for(lambda: loaded(tabs[0]))
    run_for(300)
    check("row 108 taken at its on_load by the new generation",
          view.closed and len(tabs) == 1 and ok,
          repr((view.closed, len(tabs))))


def taken_tab(path):
    """The one PdfPane tab of `path`, or None."""
    tabs = tabs_of(path)
    return tabs[0] if len(tabs) == 1 else None


@row(113)
def _():
    # R-START, the cold start (the coldstart findings: Explorer's Open With,
    # a double-click, `subl f.pdf` with Sublime closed): a read, alone,
    # clean, unmarked view in front, read before PdfPane loaded: closed at
    # the start, a PdfPane tab at its group and index, the selection with
    # it, the keyboard on it, one Viewer, no open_file (no second read),
    # its pages; the take's mark gone once it landed. Reverts: 113a
    # on_init does nothing -> Sublime's; 113b rule 1b applied to "start"
    # -> Sublime's.
    fresh()
    tab("before.txt")
    path = copy_of("cold start.pdf")
    view = sublime_holds(path)
    tab("after.txt")
    select(WIN, view)
    WIN.active = KEYBOARD[0] = view
    place = WIN.get_view_index(view)
    started()
    new = taken_tab(path)
    ok = new is not None and wait_for(lambda: loaded(new))
    run_for(300)
    check("row 113 the cold start's PDF: taken, a PdfPane tab at its place, "
          "selected, the keyboard on it, no second read",
          view.closed and new is not None and ok
          and WIN.get_view_index(new) == place
          and selected(WIN).get(0) == [new.id()]
          and WIN.active is new and not OPENED
          and STARTS.count(new.id()) == 1,
          repr((view.closed, new and WIN.get_view_index(new), place,
                selected(WIN), OPENED, STARTS)))
    check("row 113 landed: the take's mark gone",
          new is not None and not new.settings().get(V.TAKEN),
          repr(new and new.settings().get(V.TAKEN)))


@row(114)
def _():
    # D0 ("Take it over (Recommended)", his, 2026-12-09): a PDF opened
    # while PdfPane was off -- unmarked, read, alone, clean -- restored
    # out of sight, its location answered with a renderer: taken at the
    # start, the keyboard where it was, the new tab ASLEEP (no read, no
    # load), carrying the take's mark. Revert: 114a C3's branch out ->
    # its load starts.
    fresh()
    path = copy_of("opened while off.pdf")
    view = sublime_holds(path)
    front = front_file()
    started()
    new = taken_tab(path)
    viewer = V.for_view(new) if new is not None else None
    check("row 114 opened while off, out of sight: taken, asleep, no load, "
          "the keyboard kept, the take's mark on it",
          view.closed and new is not None and V.sleeping(viewer)
          and new.id() not in STARTS and WIN.active is front
          and new.settings().get(V.TAKEN) is True,
          repr((view.closed, new, V.sleeping(viewer), STARTS,
                WIN.active)))


@row(115)
def _():
    # R-START's gate: (a) a plugin reload by a real route (the harness's
    # api_ready True, as Sublime's after its start), then on_init delivered
    # by hand: a read unmarked view stays Sublime's; (b) a second on_init
    # in a start generation, after a view became read, alone and unmarked
    # (a pair whose clone closed): stays. Reverts: 115a `_at_start = True`
    # -> (a) taken; 115b the flag not ended -> (b) taken.
    fresh()
    started()
    pair_path = copy_of("second init.pdf")
    pair = sublime_holds(pair_path)
    other = clone(pair)
    other.close()
    sublime.drain()
    start_init()
    run_for(200)
    check("row 115 (b) a second on_init of the generation takes nothing",
          not pair.closed and not tabs_of(pair_path),
          repr((pair.closed, CALLS[:2])))
    fresh()
    reloaded(115, "vouched", "314")
    path = copy_of("after a reload.pdf")
    view = sublime_holds(path)
    start_init()
    run_for(200)
    check("row 115 (a) after a reload, on_init by hand: Sublime's",
          not view.closed and not tabs_of(path), repr(CALLS[:2]))


@row(117)
def _():
    # M3 (2.3): a declined view's Split View clone (activated, then
    # on_clone) and its other-group view (activated only) are declined;
    # an unmarked view's clone is not; a keyed tab's clone gets nothing.
    # Revert: 117a the call out of on_activated -> both unmarked.
    fresh()
    _p, declined = plain("m3 declined.pdf")
    split = clone_seen(declined)
    elsewhere = other_group_view(declined)
    plain_view = sublime_holds(copy_of("m3 plain.pdf"))
    plain_clone = clone_seen(plain_view)
    keyed_path, keyed, _s = opens("m3 keyed.pdf", "open_file")
    wait_for(lambda: loaded(keyed))
    keyed_clone = clone_seen(keyed)
    run_for(200)
    check("row 117 a declined buffer's other views declined; an unmarked "
          "one's and a keyed tab's not",
          split.settings().get("pdf_pane_declined") is True
          and elsewhere.settings().get("pdf_pane_declined") is True
          and not plain_clone.settings().get("pdf_pane_declined")
          and not keyed_clone.settings().get("pdf_pane_declined"),
          repr([v.settings().get("pdf_pane_declined") for v in
                (split, elsewhere, plain_clone, keyed_clone)]))


def loading_view(name):
    """Sublime's view of `name` in its read, placed, born (P-NB), the
    tick not run yet. (path, view, the bytes the read will bring)."""
    path = copy_of(name)
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    buf.encoding_read, buf.hexadecimal = WESTERN, False
    view = View(buf, WIN)
    born(view)
    select(WIN, view)
    return path, view, as_text_form(read(path))


@row(118)
def _():
    # M1 and M2 at their leaves (D1, "Reuse the 'declined' mark
    # (Recommended)"): auto-open off at the tick and at on_load ->
    # declined; no renderer answered: not at the tick ("early" says
    # nothing), at on_load reported -> declined; a refused close ->
    # unmarked (X-TAKE-REFUSED keeps its retry). Reverts: M1 out -> (a)
    # unmarked; M2 out -> (b) unmarked. No Revert arm: a view Sublime read
    # gets on_revert / on_reload, never on_load (revert-events, measured
    # 2026-12-09, both builds), so no in-session route reaches claim.
    fresh()
    V.settings().set("auto_open_pdfs", False)
    try:
        _p, ticked, _b = loading_view("m1 tick.pdf")
        sublime.drain()
        at_tick = ticked.settings().get("pdf_pane_declined")
        _p, loaded_first, _s = opens("m1 load.pdf", "open_file", early=False)
    finally:
        V.settings().erase("auto_open_pdfs")
    check("row 118 (a) M1: auto-open off -> declined, at the tick and at "
          "on_load", at_tick is True
          and loaded_first.settings().get("pdf_pane_declined") is True,
          repr((at_tick, loaded_first.settings().get("pdf_pane_declined"))))
    fresh()
    saved = V._backend, V._backend_error, V._discovery_started, \
        P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, "none here", True
    P._offered_disable = False
    try:
        _p, none, data = loading_view("m2 none.pdf")
        sublime.drain()
        at_tick = none.settings().get("pdf_pane_declined")
        read_ends(none, data)
        L.on_load(none)
        sublime.drain()
        check("row 118 (b) M2: not at the tick, declined at the reported "
              "on_load", not at_tick
              and none.settings().get("pdf_pane_declined") is True
              and any("no PDF renderer" in m for m in STATUS),
              repr((at_tick, none.settings().get("pdf_pane_declined"))))
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started, P._offered_disable = saved[2], saved[3]
    fresh()
    path = copy_of("m refused.pdf")
    refusing = sublime_holds(path)
    refusing.close = lambda on_close=None: on_close and on_close(False)
    P.claim(refusing, "load")
    sublime.drain()
    check("row 118 (c) a refused close: Sublime's, unmarked",
          not refusing.settings().get("pdf_pane_declined")
          and not tabs_of(path), repr(STATUS[-1:]))


@row(119)
def _():
    # Rule 7 at "start" (C5, rig A1): (a) an unmarked view not in front +
    # an ASLEEP PdfPane tab of the same PDF in the same window, his
    # keyboard on another file, a two-sheet selection: the view closes on
    # the next tick; keyboard, selection and front window unchanged, the
    # tab still asleep; (b) the view in front: the tab answers (focused),
    # the view closed; (c) the tab in another window, the view not in
    # front: the front window unchanged, that tab not woken (the model
    # raises no window on a focus there, so its wake is the red). Revert:
    # 119a the _in_front test out -> (a) keyboard moved, tab woken; (c)
    # that tab focused and woken.
    fresh()
    path = copy_of("twin.pdf")
    keyed = sublime_restored(path, marks=0)
    twin = sublime_holds(path)
    front = front_file()
    second = tab("second.txt")
    select(WIN, front, second)
    WIN.active = KEYBOARD[0] = front
    chosen = selected(WIN)

    def asleep():
        V.attach(keyed, on_error=V._open_failed, restored=True)
    started(asleep)
    run_for(200)
    check("row 119 (a) not in front: the twin closed; keyboard, selection, "
          "the tab asleep", twin.closed and WIN.active is front
          and selected(WIN) == chosen and not keyed.closed
          and V.sleeping(V.for_view(keyed)) and len(tabs_of(path)) == 1,
          repr((twin.closed, WIN.active, selected(WIN), chosen,
                V.sleeping(V.for_view(keyed)))))
    fresh()
    path = copy_of("twin front.pdf")
    keyed = sublime_restored(path, marks=0)
    twin = sublime_holds(path)
    select(WIN, twin)
    WIN.active = KEYBOARD[0] = twin
    started()
    run_for(200)
    check("row 119 (b) in front: the tab answers, the twin closed",
          twin.closed and WIN.active is keyed and len(tabs_of(path)) == 1,
          repr((twin.closed, WIN.active, keyed)))
    fresh()
    path = copy_of("twin elsewhere.pdf")
    other_window = Win()
    held = sublime_restored(path, marks=0)
    held.win.views_.remove(held)
    held.win = other_window
    other_window.views_.append(held)
    other_window.active = held
    twin = sublime_holds(path)
    front = front_file()
    order = list(sublime._windows)
    started()
    run_for(200)
    check("row 119 (c) the tab in another window, the twin not in front: "
          "closed, the front window unchanged, that tab still asleep",
          twin.closed and sublime._windows[0] is order[0]
          and WIN.active is front and V.sleeping(V.for_view(held)),
          repr((twin.closed, sublime._windows, order,
                V.sleeping(V.for_view(held)))))
    if other_window in sublime._windows:
        sublime._windows.remove(other_window)


@row(120)
def _():
    # C7/S14 (the designer's call): a pair left at a live open by rule 6
    # ("shared": a clone made while it read, row 98's shape), its original
    # closed: the survivor, alone, read, clean, unmarked, is taken at the
    # next start. Revert: rule 6's shared leave declined too -> it stays.
    fresh()
    clones = []
    path, native, _s = opens("shared survivor.pdf", "File > Open",
                             before_tick=lambda view: clones.append(
                                 clone(view)))
    native = NATIVE[-1]
    survivor = clones[0]
    if survivor.buf.loading:
        read_ends(survivor, survivor.buf.text)
    L.on_load(survivor)
    sublime.drain()
    native.close()
    sublime.drain()
    started()
    check("row 120 the pair's survivor: taken at the start",
          survivor.closed and taken_tab(path) is not None,
          repr((survivor.closed, tabs_of(path))))


@row(121)
def _():
    # C3, a taken tab's failure rules until it lands (V.TAKEN): views
    # taken out of sight at a start sleep; shown, a failure gives Sublime's
    # view back at the tab's place, declined -- (a) a '.pdf' that is no
    # PDF (a renderer there); (b) a location answered "none" at the wake,
    # with the report and the offer; (c) across a second start before it
    # was ever shown; (d) across a plugin reload; (e) a start with the tab
    # IN SIGHT at its rebuild: given back there, not closed by
    # _open_failed; (f) a taken tab that landed loses the mark; (g) a
    # '.pdf' renamed while its never-landed tab sleeps: followed (the take
    # recorded its identity, follow_rename's one rule), its failure given
    # back at the NEW name. (c) also: still asleep after the second start.
    # Reverts: 121a _woken ignores the mark (_kept) -> (a)-(d) dead kept
    # tabs; 121b _attach_rebuilt ignores it -> (e) closed with no
    # give-back; 121c the erase at the landing out -> (f) red; 121d the
    # take's identity record out -> (g) not followed, kept, nothing given
    # back.
    def unseen_take(path):
        view = sublime_holds(path)
        front_file()
        return view

    def shown(new, path):
        select(WIN, new)
        activate(new)
        wait_for(lambda: text_given_back(path) is not None, 15)
        run_for(300)
        return text_given_back(path)

    for arm, again in (("a", None), ("c", "start"), ("d", "reload")):
        fresh()
        path = not_a_pdf("not a pdf %s.pdf" % arm)
        unseen_take(path)
        started()
        new = taken_tab(path)
        asleep = new is not None and V.sleeping(V.for_view(new))
        if again == "start":
            started()
            new = taken_tab(path)
            asleep = asleep and new is not None \
                and V.sleeping(V.for_view(new))
        elif again == "reload":
            reloaded(121, "vouched", "314")
        new = taken_tab(path)
        back = shown(new, path) if new is not None else None
        check("row 121 (%s) a '.pdf' that is no PDF, taken asleep%s: shown, "
              "given back, declined, at the tab's place" % (
                  arm, {"start": ", a start between",
                        "reload": ", a reload between"}.get(again, "")),
              asleep and back is not None and new.closed,
              repr((asleep, new, back, OPENED)))
    fresh()
    saved = V._discovery_started, P._offered_disable
    path = copy_of("none at the wake.pdf")
    unseen_take(path)

    def unanswered():
        V._backend, V._backend_error, V._discovery_started = None, None, True
        P._offered_disable = False
    try:
        started(unanswered)
        new = taken_tab(path)
        asleep = new is not None and V.sleeping(V.for_view(new))
        V._discovered(None, "none here")
        sublime.drain()
        back = shown(new, path) if new is not None else None
        check("row 121 (b) no renderer at the wake: given back, declined, "
              "the report and the offer", asleep and back is not None
              and P._offered_disable
              and any("no PDF renderer" in m for m in STATUS),
              repr((asleep, back, STATUS[-2:])))
    finally:
        V._backend, V._backend_error = BACKEND, None
        V._discovery_started, P._offered_disable = saved
    fresh()
    path = not_a_pdf("in sight at the rebuild.pdf")
    unseen_take(path)
    started()
    new = taken_tab(path)
    select(WIN, new)
    WIN.active = new
    started()
    wait_for(lambda: text_given_back(path) is not None, 15)
    run_for(300)
    back = text_given_back(path)
    check("row 121 (e) in sight at a later start's rebuild: given back "
          "there, declined", back is not None and new.closed,
          repr((new.closed, back, OPENED)))
    fresh()
    path = copy_of("lands.pdf")
    view = sublime_holds(path)
    select(WIN, view)
    WIN.active = view
    started()
    new = taken_tab(path)
    ok = new is not None and wait_for(lambda: loaded(new))
    check("row 121 (f) a taken tab that landed: the mark gone", ok
          and not new.settings().get(V.TAKEN),
          repr(new and new.settings().get(V.TAKEN)))
    fresh()
    path = not_a_pdf("renamed asleep.pdf")
    unseen_take(path)
    started()
    new = taken_tab(path)
    moved = os.path.join(os.path.dirname(path), "renamed elsewhere.pdf")
    os.rename(path, moved)
    new.buf.name = moved            # Sublime's rename_file retargets it
    del OPENED[:]
    back = shown(new, moved) if new is not None else None
    check("row 121 (g) renamed while it slept, never landed: followed by "
          "its identity, its failure given back at the new name",
          back is not None and new.closed and OPENED == [moved],
          repr((new and new.closed, OPENED, new and new.status)))


@row(125)
def _():
    # F2: a taken tab's attach owes the find panel's half as the route's
    # own attach would: (a) rebuilt in sight at a later start -> its Viewer
    # restored; (b) woken by his activation -> not restored (by_him).
    # Revert: 125a attach_taken drops `restored` -> (a) not restored.
    def unseen(path):
        view = sublime_holds(path)
        front_file()
        return view
    fresh()
    path = copy_of("rebuilt in sight.pdf")
    unseen(path)
    started()
    new = taken_tab(path)
    select(WIN, new)
    WIN.active = new
    started()
    viewer = V.for_view(new) if new is not None else None
    check("row 125 (a) rebuilt in sight before it landed: restored (the find "
          "panel's half owed)", viewer is not None
          and not V.sleeping(viewer) and viewer.restored is True,
          repr((viewer, viewer and viewer.restored)))
    fresh()
    path = copy_of("woken by him.pdf")
    unseen(path)
    started()
    new = taken_tab(path)
    select(WIN, new)
    activate(new)
    viewer = V.for_view(new) if new is not None else None
    check("row 125 (b) woken by his activation: not restored",
          viewer is not None and not V.sleeping(viewer)
          and viewer.restored is False,
          repr((viewer, viewer and viewer.restored)))


@row(126)
def _():
    # Behaviour pins for the review's surviving mutants: (a) the keyed take
    # (loaded_keyed's, with its keys) carries no take mark (M3); (b) a LIVE
    # native take out of sight loads at once -- only the start's takes
    # sleep (M9). Reverts: the mark set for the keyed take too -> (a) red;
    # every take restored -> (b) asleep, red.
    fresh()
    path, view = keyed_read("keyed take unmarked.pdf")
    select(WIN, view)
    WIN.active = view
    L.on_load(view)
    tabs = tabs_of(path)
    new = tabs[0] if tabs else None
    check("row 126 (a) the keyed take: no take mark on its new tab",
          new is not None and new is not view
          and new.settings().get(V.TAKEN) is None,
          repr((new, new and new.settings().get(V.TAKEN))))
    sublime.drain()
    run_for(300)
    fresh()
    front = front_file()
    path, view, data = loading_view("live out of sight.pdf")
    select(WIN, front)
    WIN.active = KEYBOARD[0] = front
    sublime.drain()                     # the tick takes it
    new = taken_tab(path)
    viewer = V.for_view(new) if new is not None else None
    check("row 126 (b) a live take out of sight: loading at once, not asleep",
          new is not None and view.closed and viewer is not None
          and not V.sleeping(viewer) and new.id() in STARTS,
          repr((new, view.closed, viewer and V.sleeping(viewer), STARTS)))
    if new is not None:
        wait_for(lambda: loaded(new))
    run_for(300)


@row(122)
def _():
    # 2.5: inside a take's own close Sublime activates a neighbour; an
    # ASLEEP PdfPane neighbour stays asleep (rig 124818, 131220); the same
    # for to_sublime's close; (c) a nested close (an activation inside the
    # outer close takes a promoted preview) leaves the bracket set for the
    # rest of the outer one. Reverts: 122a the flag test out of
    # on_activated -> woken; 122b the bracket resets to False -> (c) woken.
    def neighbour_asleep(name):
        path = copy_of(name)
        keyed = sublime_restored(path, marks=0)
        V.attach(keyed, on_error=V._open_failed, restored=True)
        return keyed

    def activating(neighbours):
        real = View.close

        def close(self, on_close=None):
            for other in neighbours:
                L.on_activated(other)      # inside the close (measured)
            View.close = real
            return real(self, on_close)
        View.close = close

    fresh()
    neighbour = neighbour_asleep("asleep neighbour.pdf")
    front_file()
    _p, view, _b = loading_view("taken beside it.pdf")
    activating([neighbour])
    sublime.drain()
    run_for(200)
    check("row 122 (a) a take's close activates an asleep neighbour: it "
          "stays asleep", view.closed
          and V.sleeping(V.for_view(neighbour)),
          repr((view.closed, V.sleeping(V.for_view(neighbour)))))
    fresh()
    neighbour = neighbour_asleep("asleep beside a give-back.pdf")
    path = copy_of("given back.pdf")
    keyed = sublime_restored(path, marks=0)
    activating([neighbour])
    P.to_sublime(keyed, path)
    sublime.drain()
    run_for(200)
    check("row 122 (b) to_sublime's close: the neighbour stays asleep",
          keyed.closed and V.sleeping(V.for_view(neighbour)),
          repr((keyed.closed, V.sleeping(V.for_view(neighbour)))))
    fresh()
    later = neighbour_asleep("asleep later.pdf")
    front_file()
    preview = sublime_holds(copy_of("promoted inside.pdf"))
    preview.settings().set("pdf_pane_previewed", True)
    _p, view, _b2 = loading_view("taken outside.pdf")
    # Inside the outer take's close: the promoted preview is activated
    # (its claim takes it: an inner close), then an asleep tab.
    activating([preview, later])
    sublime.drain()
    run_for(200)
    check("row 122 (c) a nested close: the bracket held for the rest of the "
          "outer close", view.closed and preview.closed
          and V.sleeping(V.for_view(later)),
          repr((view.closed, preview.closed,
                V.sleeping(V.for_view(later)))))


@row(123)
def _():
    # C9: an unmarked read view whose file is removed before the start's
    # tick stays Sublime's (its buffer may hold the last copy). Revert:
    # the isfile test out -> closed.
    fresh()
    path = copy_of("gone before the tick.pdf")
    view = sublime_holds(path)

    def gone():
        os.remove(path)
    started(gone)
    check("row 123 its file gone at the start: Sublime's, untouched",
          not view.closed and not tabs_of(path) and view.buf.text,
          repr((view.closed, CALLS[:2])))


@row(124)
def _():
    # C11, the claims' order: (a) three unmarked views, the third in front:
    # its take is the first close; (b) a view out of sight before an
    # in-sight one in tab order, neither in front: the in-sight one's close
    # first. Reverts: 124a the sort out -> (a) last, (b) the unseen first;
    # 124b the in_sight key out -> (b) the unseen first.
    fresh()
    views = [sublime_holds(copy_of("order %d.pdf" % n)) for n in range(3)]
    select(WIN, views[2])
    WIN.active = views[2]
    del CALLS[:]
    started()
    closes = [c[1] for c in CALLS if c[0] == "close"]
    check("row 124 (a) the view in front is taken first",
          closes[:1] == [views[2].id()] and len(closes) == 3,
          repr((closes, [v.id() for v in views])))
    fresh()
    WIN.groups = 2
    unseen = sublime_holds(copy_of("order unseen.pdf"))
    behind = tab("behind.txt")
    seen = sublime_holds(copy_of("order seen.pdf"))
    seen.group = 1
    front = tab("front.txt")
    _groups(WIN)[0] = [behind.id()]
    _groups(WIN)[1] = [seen.id()]
    WIN.active = KEYBOARD[0] = front
    _groups(WIN)[0] = [front.id()]
    del CALLS[:]
    started()
    closes = [c[1] for c in CALLS if c[0] == "close"]
    check("row 124 (b) in sight before out of sight, whatever the tab order",
          closes[:2] == [seen.id(), unseen.id()],
          repr((closes, seen.id(), unseen.id())))


def side_bar_open(name, before_tick=None):
    """A side-bar preview of `name` with no activation of its own (a Down
    after ctrl+0, or a click whose activation comes after the tick): opens()'
    shift+click-above shape minus the anchor. (path, tab, native)."""
    path = copy_of(name)
    buf = Buf(path, "", modified=False, scratch=False)
    buf.state = ("read", path)
    buf.read_only = buf.loading = True
    buf.encoding_read, buf.hexadecimal = WESTERN, False
    view = View(buf, WIN)
    view.semi = True
    born(view)
    select(WIN, view)
    if before_tick is not None:
        before_tick(view)
    sublime.drain()                     # the tick
    tabs = tabs_of(path)
    return path, (tabs[0] if tabs else view), view


@row(109)
def _():
    # R6 (tk-sb2): (a) ctrl+0, then Down onto a PDF: the prior view's
    # activate+deactivate pair before the tick, no activation of the
    # preview: after the take focus_side_bar runs, so the next Down moves the
    # side bar; (b) a mouse click on a PDF row while the side bar had the
    # keyboard: the prior preview's activation before the tick, its
    # deactivation after it: no focus_side_bar, the keyboard on the new tab;
    # (c) a plain mouse click (a file had the keyboard): the same. Reverts:
    # (a) the call out; (b) the flag read at the placement, not the hold;
    # (c) never cleared at an activation.
    fresh()
    prior = tab("b.tex")
    activate(prior)
    WIN.run_command("focus_side_bar")       # ctrl+0

    def down(view):
        L.on_activated(prior)
        L.on_deactivated(prior)
    path, new, native = side_bar_open("down.pdf", down)
    check("row 109 (a) a Down onto a PDF: taken, then focus_side_bar: the "
          "next Down moves the side bar", native.closed and new is not native
          and WINDOW_COMMANDS[-1:] == ["focus_side_bar"]
          and KEYBOARD[0] == "side bar",
          repr((WINDOW_COMMANDS, KEYBOARD[0])))
    run_for(300)

    fresh()
    preview = tab("n0.txt")
    preview.semi = True
    activate(preview)
    WIN.run_command("focus_side_bar")
    del WINDOW_COMMANDS[:]
    path, new, native = side_bar_open(
        "click.pdf", lambda view: L.on_activated(preview))
    L.on_deactivated(preview)               # 2-6 ms after the tick
    check("row 109 (b) a click while the side bar had the keyboard: no "
          "focus_side_bar, the keyboard on the new tab", native.closed
          and new is not native and "focus_side_bar" not in WINDOW_COMMANDS
          and KEYBOARD[0] is new, repr((WINDOW_COMMANDS, KEYBOARD[0])))
    run_for(300)

    fresh()
    prior = tab("b.tex")
    activate(prior)
    del WINDOW_COMMANDS[:]
    path, new, native = side_bar_open("plain click.pdf")
    check("row 109 (c) a plain click: no focus_side_bar, the keyboard on "
          "the new tab", native.closed and new is not native
          and "focus_side_bar" not in WINDOW_COMMANDS and KEYBOARD[0] is new,
          repr((WINDOW_COMMANDS, KEYBOARD[0])))
    run_for(300)


def side_bar_flag():
    return WIN.id() in getattr(P, "_side_bar_has_keys", set())


@row(110)
def _():
    # Review F1 (its row 201): a stale side-bar flag from a focus loss: the
    # view in front deactivated with no activation after it (Sublime behind
    # another program: MEASURED-OLD, save_on_focus_lost runs at that
    # deactivation, active_view() still that view), then a PDF arrives by
    # an open_file whose tick comes before any activation (the order
    # unmeasured). Wanted, master's: the keyboard on the PDF's tab, no
    # focus_side_bar. Revert: the flag set at every non-widget deactivation.
    fresh()
    prior = tab("b.tex")
    activate(prior)
    L.on_deactivated(prior)                 # Sublime loses the focus
    check("row 110 the focus loss leaves the side-bar flag clear",
          not side_bar_flag())
    del WINDOW_COMMANDS[:]
    path, new, state = opens("background.pdf", "open_file")
    check("row 110 a background open: no focus_side_bar, the keyboard on "
          "the PDF's tab", "focus_side_bar" not in WINDOW_COMMANDS
          and KEYBOARD[0] is new and state["taken"],
          repr((WINDOW_COMMANDS, state["taken"])))
    wait_for(lambda: loaded(new))
    run_for(300)


@row(111)
def _():
    # Review F1 (its row 206): the same by a sheet that is no view: an
    # image sheet takes the focus (MEASURED-OLD pwfocus: it activates
    # nothing; INFERRED: the text view left deactivates), then a click on a
    # PDF row: case (c), no focus event before its tick. Wanted, master's:
    # the keyboard on the PDF. Revert: as row 110's.
    fresh()
    prior = tab("b.tex")
    activate(prior)
    L.on_deactivated(prior)                 # the image sheet has the focus
    WIN.active = None
    del WINDOW_COMMANDS[:]
    path, new, native = side_bar_open("after a figure.pdf")
    check("row 111 a PDF clicked after an image sheet: taken, no "
          "focus_side_bar, the keyboard on its tab", native.closed
          and new is not native and "focus_side_bar" not in WINDOW_COMMANDS
          and KEYBOARD[0] is new, repr(WINDOW_COMMANDS))
    run_for(300)


@row(112)
def _():
    # Review row 204, the refused close (2.3 step 4; call 3): (a) refused at
    # the tick: no line, Sublime's view again, taken at its on_load, one
    # tab; (b) refused twice: the line once, Sublime's view stays, not
    # scratch, its bytes. Revert: the refused id kept in the taken set.
    for arm in ("a", "b"):
        fresh()
        refusals = []
        real_close = View.close

        def refusing(self, on_close=None, _arm=arm):
            if (self.file_name() or "").endswith("refused %s.pdf" % _arm) \
                    and not self.settings().get("pdf_pane_path") \
                    and (_arm == "b" or not refusals):
                refusals.append(self.id())
                if on_close is not None:
                    on_close(False)
                return
            return real_close(self, on_close)
        View.close = refusing
        try:
            del STATUS[:]
            path, tab_, state = opens("refused %s.pdf" % arm, "a click")
            native = NATIVE[-1]
            run_for(300)
        finally:
            View.close = real_close
        lines = [m for m in STATUS if "could not take" in m]
        if arm == "a":
            check("row 112 (a) refused at the tick, taken at its on_load: one "
                  "tab, no line", len(refusals) == 1 and native.closed
                  and len(tabs_of(path)) == 1 and not lines,
                  repr((refusals, native.closed, lines)))
            if tabs_of(path):
                wait_for(lambda: loaded(tabs_of(path)[0]))
        else:
            check("row 112 (b) refused twice: the line once, Sublime's view "
                  "stays, not scratch, its bytes", len(refusals) == 2
                  and not native.closed and len(lines) == 1
                  and not native.is_scratch() and native.size() > 0
                  and not tabs_of(path),
                  repr((refusals, native.closed, lines, native.is_scratch())))
        run_for(200)


def _press(view, command):
    """A key or menu entry in `view`: PdfPane's own command run in it, or
    Sublime's undo/redo command through on_text_command's swap (Edit >
    Undo / Redo, soft_undo, soft_redo, redo_or_repeat: _undo_instead)."""
    classes = {"pdf_pane_undo_mark": P.PdfPaneUndoMarkCommand,
               "pdf_pane_redo_mark": P.PdfPaneRedoMarkCommand}
    if command not in classes:
        instead = L.on_text_command(view, command, {})
        command = instead[0] if instead else None
    del STATUS[:]
    if command in classes:
        classes[command](view).run(None)
    sublime.drain()
    return command


def _mark_sight(viewer, place, page, rect):
    """(Is `rect` on `page` inside `place`'s own viewport, read in its own
    rows -- a clone's lie lower where its line 0 wraps --, and how far
    below the viewport's top it is.)"""
    layout = viewer.layout
    top = place.from_layout(layout.y_at(page, rect[1]))
    bottom = place.from_layout(layout.y_at(page, rect[3]))
    y = place.viewport_position()[1]
    return (y <= top and bottom <= y + place.viewport_extent()[1]), top - y


@row(127)
def _():
    # vhB box 525 (rig 2026-12-11, 4215 + 4213): Edit > Undo pressed in a
    # Split View clone scrolled the TAB to the mark and left the clone where
    # it was. His C6b rule (2026-11-05): a clone acts on the view he is in.
    # Every route that ends in the step's reveal (D6, 8.3) reveals and
    # flashes in the view pressed in and leaves the other view where it
    # was: ctrl+z / ctrl+y (PdfPane's own commands), Edit > Undo / Redo and
    # Sublime's soft_undo, soft_redo, redo_or_repeat (swapped), Discard, and
    # Remove of a pending mark. The clone's line 0 wraps (143 px), so its
    # rows lie lower than the tab's below it (NO-CLONE2 (a)): a reveal lands
    # the mark a third down in the view's OWN rows, and "in sight" is read
    # in them ("undo, in sight": the mark 50 px under the clone's top, 93 px
    # above it in the Layout's y -- no move). Revert: the reveal in the tab
    # whichever view ran the command (every clone arm red: the tab moves,
    # the clone does not).
    page = 2                            # 0-based: page 3
    redo = ("pdf_pane_redo_mark", "redo", "soft_redo", "redo_or_repeat")
    routes = ["pdf_pane_undo_mark", "undo", "soft_undo"] + list(redo) \
        + ["Discard", "Remove", "undo, in sight"]
    for route in routes:
        for where in ("the clone", "the tab"):
            fresh()
            tag = "row 127 (%s in %s)" % (route, where)
            path, view, viewer, other = cloned(
                "c6 reveal %s %s.pdf" % (route, where.split()[1]))
            other.taller = {0: 143.0}
            tick(viewer)
            wait_for(lambda: viewer.line_boxes.get(page) is not None, 30)
            rect = tuple(float(v) for v in viewer.line_boxes[page][:4])
            viewer.add_pending(R.PageAnnotation(page, "Highlight", [rect], "",
                                                V.HIGHLIGHT_COLOUR))
            if route in redo:
                viewer.history_move(V.history.UNDO)     # something to redo
            run_for(800)
            tab_place, clone_place = viewer.tab_place, viewer.place(other)
            if where == "the clone":
                pressed, still = other, view
                pressed_place, still_place = clone_place, tab_place
            else:
                pressed, still = view, other
                pressed_place, still_place = tab_place, clone_place
            # Remove is a click on the mark: in sight where pressed.
            pressed_place.goto(3 if route == "Remove" else 56)
            still_place.goto(41)
            if route == "undo, in sight":
                pressed_place._scroll_to((0.0, pressed_place.from_layout(
                    viewer.layout.y_at(page, rect[1])) - 50.0))
            run_for(300)
            before = (pressed.viewport_position(), still.viewport_position())
            viewer.flash = None
            if route == "Discard":
                discard(pressed)
                ran = "discard"
            elif route == "Remove":
                layout = viewer.layout
                x = viewer.paper_left() + (rect[0] + rect[2]) / 2.0 \
                    * layout.page_size(page)[0] / layout.boxes[page].w_pt
                y_in = pressed_place.from_layout(
                    layout.y_at(page, (rect[1] + rect[3]) / 2.0))
                P.PdfPaneRemoveHereCommand(pressed).run(
                    None, {"x": x, "y": y_in - pressed.y})
                ran = "remove" if not viewer.pending else None
            else:
                ran = _press(pressed, route.split(",")[0])
            run_for(800)
            after = (pressed.viewport_position(), still.viewport_position())
            flash = viewer.flash[0] if viewer.flash is not None else None
            seen, below = _mark_sight(viewer, pressed_place, page, rect)
            # Its mark in sight already: no move. Else a third down (300 of
            # the model's 900 px), in the pressed view's own rows.
            moved = route not in ("Remove", "undo, in sight")
            placed = abs(below - 300.0) < 1.0 if moved else below > 0
            print("%s: ran %r, pressed %r -> %r, other %r -> %r, flash %r, "
                  "in sight %r (%.1f px down), pending %d, said %r"
                  % (tag, ran, before[0], after[0], before[1], after[1],
                     flash, seen, below, len(viewer.pending), STATUS[-1:]))
            check("%s: revealed and flashed in the view pressed in, the "
                  "other view left where it was" % tag,
                  ran is not None and seen and placed and flash == page
                  and after[1] == before[1]
                  and (after[0] != before[0]) == moved,
                  repr((ran, before, after, flash, seen, below)))
            run_for(200)


@row(128)
def _():
    # K4 (xplat-fix part 1, section A): the bar lines that name a key name
    # this platform's (keys.name) -- on macOS super+, as OSX's keymap binds
    # them; elsewhere as before. Each line is driven through its own route
    # under each platform: ctrl+s and ctrl+shift+s with a stale disk-changed
    # setting (press again), a highlight, Remove of a saved note, a note
    # added and a note written (and the note panel's caption, plumbing
    # only: Sublime's own shift+enter on every platform). Revert: name()
    # always the Windows form -> every darwin arm red.
    expected = {
        "darwin": {"save": "PdfPane: press super+s again",
                   "save as": "PdfPane: press super+shift+s again",
                   "highlight": "PdfPane: highlighted word -- super+s to keep "
                                "it, or \"Discard unsaved marks\"",
                   "remove": "PdfPane: text will be removed -- super+s to do "
                             "it, super+z to keep it",
                   "added": "PdfPane: note added -- super+s to keep it",
                   "written": "PdfPane: note written -- super+s to keep it",
                   "caption": "Note (shift+enter for a line break):"},
        "linux": {"save": "PdfPane: press ctrl+s again",
                  "save as": "PdfPane: press ctrl+shift+s again",
                  "highlight": "PdfPane: highlighted word -- ctrl+s to keep "
                               "it, or \"Discard unsaved marks\"",
                  "remove": "PdfPane: text will be removed -- ctrl+s to do "
                            "it, ctrl+z to keep it",
                  "added": "PdfPane: note added -- ctrl+s to keep it",
                  "written": "PdfPane: note written -- ctrl+s to keep it",
                  "caption": "Note (shift+enter for a line break):"}}
    for platform in ("darwin", "linux"):
        fresh()
        tag = "row 128 K4 (%s)" % platform
        path = copy_of("k4 keys %s.pdf" % platform, SMALL)
        saved_notes(path, ["alpha", "beta"])
        view, viewer = open_tab(path)
        annots_ready(viewer)
        got = {}
        with sublime.on_platform(platform):
            # A stale disk-changed setting, no marks: press the key again.
            for arm, args in (("save", {}), ("save as", {"as": True})):
                view.settings().set("pdf_pane_disk_changed", True)
                del STATUS[:]
                P.PdfPaneSaveAskCommand(view).run(None, **args)
                got[arm] = STATUS[-1] if STATUS else None
            viewer._highlight_done(0, ("word", ELSEWHERE), None)
            got["highlight"] = view.get_status("pdfpane_sync")
            viewer.remove_annotation(record_of(viewer, "alpha"))
            got["remove"] = view.get_status("pdfpane_sync")
            del PANELS.shown[:]
            open_note(view, viewer)
            got["caption"] = PANELS.shown[-1] if PANELS.shown else None
            del STATUS[:]
            PANELS.answer("gamma")
            sublime.drain()
            got["added"] = STATUS[-1] if STATUS else None
            open_note(view, viewer, annot=record_of(viewer, "beta"))
            del STATUS[:]
            PANELS.answer("beta, edited")
            sublime.drain()
            got["written"] = STATUS[-1] if STATUS else None
        for arm, text in expected[platform].items():
            check("%s: %s%s" % (tag, arm, " (plumbing only)"
                                if arm == "caption" else ""),
                  got.get(arm) == text, repr(got.get(arm)))
        run_for(300)


@row(129)
def _():
    # v32-F1 (G6 on the dev rig, 4215 and 4213: the panel never showed, the
    # console said "PdfPane: deferred command failed: String required"):
    # the no-renderer quick panel shows. A PDF opened while discovery runs;
    # the answer is no renderer, with a set mutool_path holding & and <;
    # PdfPane's own route (the waiter, attach_taken, the offer) to the
    # window's panel, which takes the rows only as Sublime would
    # (sublime.checked_quick_panel). Revert: _item hands annotation=None on
    # -> 'String required', the console line, no panel.
    import html
    odd = "/no&<pe/mutool"
    verdicts = [(R.native_place(), "mutool", R.ENTRY_WRONG,
                 "mutool_path is set to %r, which does not run as mutool."
                 % odd, "mutool_path", odd)]
    saved = V._backend, V._backend_error, V._discovery_started, \
        P._offered_disable
    V._backend, V._backend_error, V._discovery_started = None, None, True
    P._offered_disable = False
    WIN.quick_up, WIN.quick_items = False, None
    console = io.StringIO()
    try:
        path, view, at_return = opens("no renderer panel.pdf")
        with contextlib.redirect_stdout(console):
            V._publish_for(V._NATIVE, None, "the error", (),
                           resolution=R.Resolution(None, "the error", [],
                                                   verdicts))
            sublime.drain()
        said = console.getvalue()
        items = WIN.quick_items or []
        rows = [(item.trigger, list(item.details), item.annotation)
                if isinstance(item, sublime.QuickPanelItem) else item
                for item in items]
        check("row 129 (v32-F1) no renderer: the panel shows, and no "
              "deferred command failed", WIN.quick_up
              and "deferred command failed" not in said,
              repr((WIN.quick_up, said[-300:])))
        check("row 129 (v32-F1) its two rows, as Sublime takes them: Keep "
              "(two detail lines, the second how the PDF comes back) and "
              "Turn off; no annotation",
              [row[0] for row in rows] == ["Keep opening PDFs in PdfPane",
                                           "Turn off auto-open for PDFs"]
              and len(rows[0][1]) == 2
              and rows[0][1][1].endswith(R.REOPEN_DECLINED)
              and rows[1][1] == ["PDFs stay ordinary tabs; open them from "
                                 "the palette instead"]
              and [row[2] for row in rows] == ["", ""], repr(rows))
        shown = html.unescape(rows[0][1][0]) if rows else ""
        check("row 129 (v32-F1) row 0's set path: & and < escaped once in "
              "the HTML details, so the panel shows them literally",
              bool(rows) and "'/no&amp;&lt;pe/mutool'" in rows[0][1][0]
              and "'/no&<pe/mutool'" in shown and "&amp;" not in shown,
              repr(rows[0][1][0] if rows else None))
    finally:
        V._backend, V._backend_error, V._discovery_started, \
            P._offered_disable = saved
        WIN.quick_up, WIN.quick_items = False, None
    run_for(200)


# ------------------------------------------------------------------------ run

# The read-back rows run under THE BELT (savenet_probe's BELT: the buffer's
# reload_file_on_change kept true), where F1's dormant read-back still acts.
BELT_ROWS = {64, 81}

wanted = [int(a) for a in sys.argv[1:] if a.isdigit()]
for number in sorted(ROWS):
    if wanted and number not in wanted:
        continue
    fn, runs = ROWS[number]
    BELT[0] = number in BELT_ROWS
    fresh()
    try:
        fn()
    except Exception as e:
        traceback.print_exc()
        check("row %d ran to its end" % number, False, repr(e))
    sentinel(number)
print("model fallbacks touched (no-ops):", sorted(UNKNOWN))
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

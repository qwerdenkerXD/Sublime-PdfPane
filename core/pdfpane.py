"""Commands and event wiring for PdfPane.

Nothing here does any work of its own: it resolves what the user meant, hands
it to viewer.py, and keeps the failures non-destructive. The one rule that
shapes this file is that PdfPane must never take a tab away from someone
before it can put a page in its place.
"""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import traceback

import sublime_plugin

from . import host as sublime
from . import viewer as V
from . import findui
from . import matches
from . import renderer as R
from . import pdftext
from . import declined
from . import history
from . import listing
from . import savenet
from . import selfcheck
from . import printing          # already imported via selfcheck: no new cycle
from . import findpdf
from . import status

# The build floor: 4213, his decision. It was raised because set_name kept a
# view's file_name() there (save-net/unnamed, 2026-10-16; on 4200 it clears
# it, 2026-08-29), but SG R-12 (2026-10-27) saw 4213 clear it too, from a
# callback on a dirty tab, and no rule depends on it any more: S-3' accepts
# a nameless off tab, and S-6' retargets a stuck tab back to its resting
# name after its caption. Whether to keep 4213 is his to say again (RN-1
# measures the cause). Package Control will
# happily load this into ST3's 3.3 host -- where subprocess.run does not
# exist -- if the channel entry is ever published without its sublime_text
# key.
MIN_BUILD = 4213

# Offering to turn auto-open off is help the first time and nagging the
# second, so it happens once per session.
_offered_disable = False


def pdf_files(names):
    return [n for n in names if n and n.lower().endswith(".pdf")]


def disable_auto_open():
    V.settings().set("auto_open_pdfs", False)
    unsaved = V.save_settings_safely()
    sublime.status_message(
        "PdfPane: auto-open is off; use 'PdfPane: Open PDF' when you want it"
        + (" -- %s" % unsaved if unsaved else ""))


def offer_disable_auto_open(window, path=None):
    """The one-click way out when there is no renderer (for `path`'s
    location: the tool map's R-READERS).

    A modal is what the prototype did, and it fired on every PDF opened; this
    is a quick panel, dismissible with escape, shown once.
    """
    global _offered_disable
    if _offered_disable or window is None:
        return
    _offered_disable = True
    # A setting or a probe that kept a tool out is what to fix, not an
    # install (R3-9 row 5).
    short = R.tool_trouble(V.discovery_trouble(path))
    items = [
        ["Keep opening PDFs in PdfPane",
         "%s -- see the console" % short if short
         else "install a renderer and it will work -- see the console"],
        ["Turn off auto-open for PDFs",
         "PDFs stay ordinary tabs; open them from the palette instead"],
    ]

    def chosen(index):
        if index == 1:
            disable_auto_open()

    sublime.show_quick_panel(window, items, chosen)


# How much of a file's tail is searched for /Encrypt. The key sits in the
# trailer dictionary -- or in the cross-reference stream's own dictionary in
# PDF 1.5+ -- and both live at the end of the file; an incremental update
# appends a further trailer after them. Measured on mutool 1.23.10's own
# output: the last /Encrypt is 185 bytes from the end of an RC4-128 file and
# 504 bytes from the end of an AES-256 one, so 64 KB is generous.
ENCRYPT_TAIL = 64 * 1024


def looks_encrypted(path):
    """Is this document worth asking the backend about before opening a tab?

    A gate, not an answer. The real test is a geometry() call, and paying for
    one before every open is not free: measured on a 152 KB fixture, 5.3 ms
    on ext4 and 37.8 ms for the same file across /mnt/c, against 0.05 ms and
    2.7 ms for this read. Encrypted PDFs are rare and everyone would pay.

    A false positive costs one probe that succeeds, which is also what an
    owner-password-only document does: mutool opens one without a password
    although /Encrypt is there (measured), so the gate must lead to a probe
    and never straight to a prompt. A false negative leaves exactly the
    behaviour that was there before -- the renderer's own refusal.
    """
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - ENCRYPT_TAIL))
            return b"/Encrypt" in f.read()
    except OSError:
        return False


def unlock(window, path, proceed):
    """Ask for the password an encrypted document needs, then `proceed`.

    Before this, an encrypted PDF had no way in at all: the tab opened,
    geometry() raised R.PasswordRequired, and the tab closed again behind a
    status message that was gone before it could be read.

    `proceed(password)` is called with the password that worked, or None for
    a document that needed none. The backends are deliberately stateless
    about it -- a password belongs to a tab, not to a process -- so the
    Viewer holds it and passes it to every later call it makes for this
    document: render, text, stext, outline, links. Handing it to the backend
    once and forgetting it would unlock the geometry probe and nothing else,
    which is a document that opens and then renders no pages.

    This is the route with no tab yet (it asks at once, his QF3). A tab that
    is already open is never asked
    here: open_at finds it first, and the in-place ask (_front) asks it only
    while it is in front.
    """
    name = os.path.basename(path)
    if not looks_encrypted(path):
        # No print: this is every ordinary PDF, on every open.
        return proceed(None)
    # From here on it says what it did, unconditionally. An encrypted
    # document is rare, the chain is four hops long and three of them are on
    # other threads, and "it did not ask" arrived once with nothing in the
    # console to say which hop dropped it.
    print("PdfPane: %s looks encrypted -- probing the renderer" % name)
    # Discovery is lazy and asynchronous, so the backend is None for the
    # first second of a session -- and the first PDF of a session is exactly
    # when someone opens one. Reading the backend straight out of the module
    # skipped the probe on that path, the tab opened without a password, and
    # the only report was a console line that scrolled away: "is encrypted
    # and needs a password", from the Viewer, with no prompt behind it.
    # with_backend_for() waits for the answer instead -- the PDF's
    # location's: the probe runs with the tool the tab will open with (the
    # tool map's R-READERS, RL7).
    def ready():
        back = V.backend_for(path)
        # No backend is a different failure with its own message; opening
        # says it.
        if back is None:
            print("PdfPane: %s: no renderer to probe with, opening anyway"
                  % name)
            return proceed(None)
        # His PdfPane: Open waits on this probe: its late answer is an act
        # of his that did nothing, so it says K-8 (review F6).
        _check_password(window, path, back, None, proceed, acted=True)

    V.with_backend_for(path, ready)


def _verdict(back, path, password):
    """One geometry() probe of `path` with `password` (None: without one),
    on the caller's thread: "opens", "needs" (a password, or another one)
    or "other" (a failure of another kind, said on the console). The one
    probe of both routes: the open route's unlock and the in-place ask."""
    try:
        if password is None:
            back.geometry(path)
        else:
            back.geometry(path, password=password)
        return "opens"
    except R.PasswordRequired:
        # Named through the module and never imported by name: see the
        # note in viewer.py. `except PasswordRequired` here is what let an
        # encrypted document open without a prompt -- the class this module
        # bound at import was the previous one, and the branch below caught
        # it instead and said "another reason", quoting a message only
        # PasswordRequired ever produces.
        return "needs"
    except Exception as e:
        if getattr(e, "recoverable", False):
            # A recoverable DamagedDocument -- a reading mutool had to
            # repair whose pages agree, or one without %%EOF -- opens, with
            # its line on the page line (EOF 1.4).
            return "opens"
        # Not this function's failure to report: opening the tab raises the
        # same thing again, and the Viewer says it in one place -- but which
        # of the two happened decides whether a prompt appears, so the
        # reason is worth a line. The class name is in it because the last
        # time this line printed, the class WAS the answer. Worded by what
        # this probe carried (A3-5): with his typed password the tab opens
        # with it, not without one.
        print("PdfPane: %s: the probe failed for another reason (%s: %s); "
              "opening %s"
              % (os.path.basename(path), type(e).__name__, e,
                 "without a password" if password is None
                 else "with the password given"))
        return "other"


def _check_password(window, path, back, password, proceed, acted=False):
    """The open route's probe (no tab yet), off the UI thread, and what its
    answer means. `acted`: an act of his waits on this probe (PdfPane:
    Open), so a late answer says K-8 as his typed password's does."""

    def work():
        wrong = _verdict(back, path, password) == "needs"
        # `again` is what tells the reader their password was refused rather
        # than that the document simply wants one: the first probe carries no
        # password, so only a later one can be wrong.
        # His typed password's answer: K-8 if it comes too late (F6); and
        # the probe his Open waits on. Not an in-place tab's first probe,
        # which no act of his started (A1-6 a).
        def answer():
            if not wrong:
                return proceed(password)
            _ask_password(window, path, back, proceed,
                          again=password is not None)
        sublime.set_timeout(answer, 0,
                            late_line=acted or password is not None)

    threading.Thread(target=work, daemon=True).start()


def _ask_password(window, path, back, proceed, again=False):
    name = os.path.basename(path)
    window = window or sublime.active_window()
    if window is None:                          # nothing to ask in
        message = ("PdfPane: %s needs a password and there is no window to "
                   "ask in" % name)
        print(message)
        return sublime.status_message(message)
    print("PdfPane: asking for the password to %s" % name)
    # show_input_panel is the only text prompt a package has, and it does not
    # mask: the password is on screen as it is typed. There is no masked
    # input in the API to use instead, so the README says so rather than
    # pretending otherwise.
    sublime.show_input_panel(
        window, "%sPassword for %s:" % ("Wrong password. " if again else "", name), "",
        lambda text: _check_password(window, path, back, text, proceed),
        None,
        lambda: sublime.status_message("PdfPane: %s needs a password" % name))


# -------------------------------------------------------------- native opening
#
# The take-over (~/.claude-scratch/pdfpane/takeover/design.md, rev 2): a PDF
# opened natively is taken over before Sublime reads it. Its buffer's
# on_new_buffer posts a check; the first tick finds the view placed and still
# loading (every route measured, tk-ev) and claims it: closed, and PdfPane's
# own tab opened at its place. Routes with no early event fall back to the
# read's on_load (2.1 (2)), and a Goto Anything preview to the Enter that
# makes it a tab (2.1 (3)).

#: Views taken over (closed for a PdfPane tab): a closed view still gets its
#: on_load when its read had got far enough (tk-proto), and is never taken
#: twice (2.2 rule 1).
_taken = set()
#: Views whose close was refused once (2.3 step 4).
_refused = set()
#: Buffers born inside a project or workspace window command: they wait for
#: their on_load (2.2 rule 5; the bracket, tk-ws).
_wait_for_load = set()
#: Window ids inside a window command whose name holds "project" or
#: "workspace" (rule 5's bracket): set at its on_window_command, cleared at
#: its post, or on the next tick should no post come.
_in_project_command = set()
#: Window ids whose side bar has the keyboard (2.3 step 6, R6): set at
#: focus_side_bar and at a view's deactivation, cleared at any activation in
#: the window (tk-sb2).
_side_bar_has_keys = set()
#: How many ticks a buffer's check waits for its view to be placed (never
#: seen: tick 1 met every route placed, +3...26 ms).
PLACE_TICKS = 20
#: R-START (~/.claude-scratch/pdfpane/coldstart/design.md, rev 2.1): this
#: generation was imported at Sublime's start. Sublime imports every plugin
#: before api_ready at a start and after it at any later load (a reload, an
#: off/on, an upgrade): sublime_plugin.py 27, 413, 536. Ended by the
#: listener's first on_init (start_claims).
_at_start = not getattr(sublime_plugin, "api_ready", True)
#: 2.5: inside take_over's or to_sublime's own close. Sublime activates a
#: neighbour inside the close; an asleep tab there is not woken by it, for
#: the take or the give-back puts the keyboard back right after (rig 124818,
#: 131220). Saved and restored around each close: closes nest.
_closing_for_us = False


def _is_pdf_name(name):
    return bool(name) and name.lower().endswith(".pdf")


def new_buffer(buffer):
    """on_new_buffer (2.1 (1)): a buffer named after a .pdf posts its check;
    nothing else happens inside the hook, which fires INSIDE open_file and
    its kin, before their callers set anything on the view (to_sublime's
    and Open as Text's declined mark, tk-proto)."""
    try:
        name = buffer.file_name()
    except Exception:
        return
    if not _is_pdf_name(name):
        return                              # R8: panels, widgets, own tabs
    if _in_project_command:
        _wait_for_load.add(buffer.id())     # rule 5's bracket
    sublime.set_timeout(lambda: _arrived(buffer, PLACE_TICKS), 0)


def _arrived(buffer, ticks):
    """The posted check: the buffer's view, placed -- a window and a sheet
    (R3: a transient sheet's index is -1) -- is claimed at "early". Not
    placed yet and still loading: posted again, a few ticks at most; a read
    view is nothing here (its on_load came, or comes)."""
    views = buffer.views()
    placed = [view for view in views
              if view.window() is not None and view.sheet() is not None]
    if placed:
        return claim(placed[0], "early")
    if ticks > 1 and any(view.is_loading() for view in views):
        sublime.set_timeout(lambda: _arrived(buffer, ticks - 1), 0)


def start_claims(views):
    """R-START (2.1): the start's on_init -- `views`, Sublime's list of
    every view that is not loading -- once per generation, and only for a
    generation imported at the start. Every PDF view among them gets the
    rules at "start", one tick each, the view in front first, then the
    views in sight, then the rest in Sublime's order: a view Sublime read
    before PdfPane loaded (a command line's file, a restored view) had no
    on_load and never will (coldstart findings: Sublime reads a cold
    start's file before the plugin host loads; the replay's tick leaves a
    read view, rule 1b)."""
    global _at_start
    if not _at_start or too_old():
        return
    _at_start = False
    pdfs = [view for view in views if _is_pdf_name(view.file_name())]
    pdfs.sort(key=lambda view: (not _in_front(view, view.window()),
                                not V.in_sight(view)))
    for view in pdfs:
        sublime.set_timeout(lambda view=view: claim(view, "start"), 0)


def carry_declined(view):
    """M3 (2.3): an unkeyed view of a PDF whose buffer has another view
    declined is declined too -- a Split View clone carries no custom
    setting at its birth (rig, 4215 + 4213), and a click into another group
    makes a view of the buffer with only on_activated. So a clone that
    outlives Open as Text's view stays Sublime's at the next start. It
    runs at every activation, before the find panel's record: a raise is
    printed, and the event goes on (as adopt_survivor)."""
    try:
        settings = view.settings()
        if not _is_pdf_name(view.file_name()) \
                or settings.get("pdf_pane_declined") \
                or settings.get("pdf_pane_path"):
            return
        if any(other.id() != view.id()
               and other.settings().get("pdf_pane_declined")
               for other in V.buffer_views(view)):
            settings.set("pdf_pane_declined", True)
    except Exception:
        traceback.print_exc()


def project_command(window, command_name, post):
    """Rule 5's bracket: a window command whose name holds "project" or
    "workspace" opens it, its post closes it; a command that never posts is
    closed on the next tick (the buffers it makes are made inside it)."""
    if window is None or not ("project" in command_name
                              or "workspace" in command_name):
        return
    if post:
        _in_project_command.discard(window.id())
        return
    _in_project_command.add(window.id())
    sublime.set_timeout(lambda: _in_project_command.discard(window.id()), 0)


def side_bar_keys(window, has):
    """R6's flag: the side bar has the keyboard in `window`, or not."""
    if window is None:
        return
    if has:
        _side_bar_has_keys.add(window.id())
    else:
        _side_bar_has_keys.discard(window.id())


def claim(view, at):
    """open_natively's rules, in its order, for a view that may still read
    (2.2): "early" (the tick), "load" (on_load), "promoted" (a Goto Anything
    preview made a tab), "start" (the start's on_init, R-START) or "entry".
    The view taken over, or None."""
    name = view.file_name() or ""
    # 1. Not a PDF, a stopped generation (G-1''), a closed view (its late
    # on_load, tk-r4-take), or one taken already: nothing.
    if not _is_pdf_name(name) or sublime.retired:
        return None
    if not V.live(view) or view.id() in _taken:
        return None
    loading = view.is_loading()
    # 1b. At the tick, only a view in its read (R1): a read one had its
    # on_load, or was read before this generation (the start's replay; the
    # start's on_init claims those at "start", R-START).
    if at == "early" and not loading:
        return None
    # 2. Keyed: a Viewer's, or a tab whose loading may be the workspace's
    # copy (2.4) -- never at the tick; its on_load is loaded_keyed's.
    if view.settings().get("pdf_pane_path"):
        return None
    # 3. A Goto Anything row waits to be a tab (NO-GOTO): marked, at its
    # tick, so Enter while it reads takes it then.
    sheet = view.sheet()
    if sheet is not None and sheet.is_transient():
        view.settings().set("pdf_pane_previewed", True)
        return None
    # 4. Declined; auto-open off -- left on purpose, so declined from now on
    # (M1: it stays Sublime's at every later start, D1).
    if view.settings().get("pdf_pane_declined"):
        return None
    if not V.settings().get("auto_open_pdfs", True):
        view.settings().set("pdf_pane_declined", True)
        return None
    # 5. A buffer a project or workspace command brought back waits for its
    # on_load (the bracket); rule 6's dirty test, at the tick, is the other
    # belt (tk-ws: a dirty copy reads dirty at its tick).
    if at == "early" and view.buffer_id() in _wait_for_load:
        return None
    # 6. Adoptable: for a view still in its read, alone, not scratch, not
    # dirty (ours_by_content would pass an empty read-only buffer).
    if loading:
        if len(V.buffer_views(view)) > 1 or view.is_scratch() \
                or view.is_dirty():
            return None
    elif not V.adoptable(view):
        return None
    # At the start, its file must be there (C9): a clean view whose file
    # went since Sublime read it may hold the last copy of the bytes.
    if at == "start" and not os.path.isfile(name):
        return None
    window = view.window() or sublime.active_window()
    # 7. Another tab shows the PDF: it answers (R7), and this view goes --
    # at once while it reads (nothing can be typed in it), else on the next
    # turn (N6: an edit typed meanwhile keeps it). At the start only the view
    # in front makes it answer (C5, rig A1): a view he is not looking at
    # just goes, moving no keyboard, selection, window or sleep.
    if V.find_view(window, name) is not None:
        if at != "start" or _in_front(view, window):
            open_at(window, name)
        if loading:
            view.set_scratch(True)
            _close_binary(view)
        else:
            sublime.set_timeout(lambda: _close_binary(view), 0)
        return None
    # 8. No renderer for its location: at the tick its read goes on, and
    # its on_load says it, once -- and declines it (M2: it stays Sublime's
    # at every later start, D1).
    if V.no_renderer_for(name):
        if at != "early":
            V.report_no_backend(name)
            offer_disable_auto_open(window, name)
            view.settings().set("pdf_pane_declined", True)
        return None
    # 9. Taken over; at the start, an unseen take sleeps (2.4).
    return take_over(view, name, restored=at == "start")


def open_natively(view):
    """on_load of a view that is no PdfPane tab's: the fallback (2.1 (2)),
    for a view the tick did not take."""
    return claim(view, "load")


def preview_made_tab(view):
    """on_activated: Enter made a transient preview a tab (NO-GOTO: the same
    view, activated, with no on_load; still loading when Enter came at once),
    so the rules run now: one still transient is marked again there. Only
    for a view its tick or on_load marked: an old byte tab's activation does
    nothing. A preview whose file has gone since stays Sublime's: its buffer
    is the last copy. The tab that took it over, or None."""
    if view.settings().get("pdf_pane_previewed"):
        view.settings().erase("pdf_pane_previewed")
        if os.path.isfile(view.file_name() or ""):
            return claim(view, "promoted")
    return None


def take_over(view, path, password=None, keys=None, restored=False):
    """`view`, Sublime's view of the PDF `path` -- in its read, or read --
    is closed and PdfPane's own tab opened in its place (2.3): the same
    group and index, the selection it was part of, the keyboard where it
    was, the reader's window in front, the side bar's keyboard back to it
    (R6). Scratch first, so no close asks. Everything after the close is
    inside its callback (NO-LONE). `keys`: a keyed tab's carry (2.4): set on
    the new tab, which the caller attaches; else the new tab is attached
    here with the native route's failure rules (attach_taken), and carries
    V.TAKEN until it lands (R-START 2.4). `restored`: the start's take
    (claim at "start"): a new tab no view shows sleeps, as a restored
    PdfPane tab does. The new view, or None."""
    # 1. Hold, before anything moves.
    window = view.window()
    group, index = window.get_view_index(view)
    sheet = view.sheet()
    sheet_id = sheet.id() if sheet is not None else None
    in_group = {each.id() for each in window.selected_sheets_in_group(group)}
    joins = len(in_group) > 1 and sheet_id in in_group
    held = V.hold_place([window])
    reader = sublime.active_window()
    side_bar = window.id() in _side_bar_has_keys
    carried = V._carried.pop(view.id(), None)
    # 2. Taken, then scratch.
    _taken.add(view.id())
    view.set_scratch(True)
    outcome = [None]

    def closed(did_close):
        if not did_close:
            # 4. Sublime's view again: its on_load tries once more.
            _taken.discard(view.id())
            view.set_scratch(False)
            if carried is not None:
                V._carried[view.id()] = carried
            if keys is None and (view.id() in _refused
                                 or not view.is_loading()):
                _say("PdfPane: could not take %s over -- it stays Sublime's "
                     "view" % os.path.basename(path))
            _refused.add(view.id())
            return
        # 5. The open: new_file and its name (K-CAP), the carried keys,
        # prepare_view's keys and retarget -- no read.
        new = V._new_tab(window, path, False, joins)
        if keys:
            settings = new.settings()
            for key, value in keys.items():
                settings.set(key, value)
        if carried is not None:
            V._carried[new.id()] = carried
        if keys is None:
            # Until it lands, a failure gives it back -- after a wake, a
            # restart or a reload too (R-START 2.4) -- and a rename is
            # followed: the file's identity, as a landing records it, so
            # follow_rename's one rule can follow a tab that never landed.
            new.settings().set(V.TAKEN, True)
            try:
                new.settings().set("pdf_pane_identity", savenet.identity_text(
                    savenet.identity(os.stat(path))))
            except OSError:
                pass
        V.prepare_view(new, path)
        outcome[0] = new
        # 6. Place and restore.
        V.put_in_place(window, new, group, index, held, view.id(), sheet_id)
        if reader is not None and reader.id() != window.id():
            reader.bring_to_front()
        # R6: the side bar had the keyboard (a browse with the arrows): it
        # gets it back, so the next Down goes on (tk-sb2).
        if side_bar:
            window.run_command("focus_side_bar")

    # 3. The close.
    with _our_close():
        view.close(closed)
    new = outcome[0]
    if new is None or keys is not None:
        return new
    # 7. Attach, last: the native route's rules.
    if restored and V._sleeps(new):
        # R-START: an unseen take sleeps as a restored PdfPane tab does
        # (idle-lazy 4.1; the tool map's W8): no lookup, no read. Its wake
        # attaches by attach_taken (V.TAKEN).
        V.attach(new, password, on_error=_adoption_failed, restored=True)
        return new
    V.with_backend_for(path, lambda: attach_taken(new, password))
    return new


def attach_taken(view, password=None, restored=False):
    """A taken tab's attach -- the native route's failure rules, at the
    take, at its wake, and at a rebuild until it has landed (V.TAKEN;
    viewer.py reaches it through the package): no renderer for its
    location -> Sublime's view back (declined), the report, the offer; a
    failed load -> given back (_adoption_failed). Path and window are read
    now, never held (a rename-follow or a Save As moves them). Its location
    has answered. `password`: the take's own (the entry's unlock), on the
    take's route only; a wake or a rebuild uses the carry's. `restored`:
    the rebuild's and a wake's, as their own attach would pass it (its
    landing owes the find panel's half). Never asleep here: the take's and
    a wake's tab is seen, a rebuild's in sight. The Viewer, or None."""
    if not V.live(view):
        return None
    path = view.settings().get("pdf_pane_path")
    window = view.window() or sublime.active_window()
    # Its location's answer (the tool map's R-READERS).
    if V.backend_for(path) is None:
        _give_back(view, path, "no PDF renderer found")
        V.report_no_backend(path)
        offer_disable_auto_open(window, path)
        return None
    return V.attach(view, password, on_error=_adoption_failed,
                    restored=restored, sleep=False)


@contextlib.contextmanager
def _our_close():
    """The 2.5 bracket around take_over's and to_sublime's own close: an
    asleep tab Sublime activates inside it is not woken by that. The old
    value comes back after, never False: closes nest (an activation inside
    one can promote a preview whose claim takes it)."""
    global _closing_for_us
    was = _closing_for_us
    _closing_for_us = True
    try:
        yield
    finally:
        _closing_for_us = was


def _adoption_failed(view, path, message, unlockable=True):
    """attach's on_error on this route: `view` may have closed meanwhile."""
    if V.live(view):
        _give_back(view, path, message, unlockable)


def _give_back(view, path, message, unlockable=True):
    """The load failed: Sublime's own view of the file comes back, unless a
    widget holds the keyboard: a reopen would leave it in an editable byte view
    (P5b), so the tab is kept with its line. _open_failed keeps its own rule,
    and its line."""
    if findui.focused_widget(view.window()) is not None:
        return V._kept(view, path, message, unlockable)
    V._open_failed(view, path, message, unlockable, closer=to_sublime)


def to_sublime(view, path, asked=False):
    """Close `view` and open `path` as Sublime would, declined, so its on_load
    leaves it alone: at its group and index, with the selection it was part of,
    the keyboard where it was and the reader's window in front (P5, P5b,
    P18). K2 is asked here, so no later caller goes round it. Everything after
    the close is synchronous inside close()'s callback, so a lone window lives
    and no reload comes between (NO-LONE). `asked`: he asked for this view, so
    the focus stays on it, as Sublime's open would leave it.

    A selection is read at the callback's first line: any later, the open has
    collapsed it (P5b-sel), and every group's, since select_sheets sets them
    all. open_file takes the focus and raises its window, so both go back.
    The group's selection comes back whenever it held two sheets or more,
    the view among them or not (review F2): the reopened view joins it where
    the view was in it, or where he asked for it (the 084 rule); a view
    hidden behind it stays hidden."""
    if not V.may_close(view):
        return V._kept(view, path, "it holds marks not yet written")
    window = view.window()
    group, index = window.get_view_index(view)
    sheet_id = view.sheet().id()
    in_group = {sheet.id() for sheet in window.selected_sheets_in_group(group)}
    was_multi = len(in_group) > 1
    joins = sheet_id in in_group or asked
    active = window.active_view()
    focus = None if asked or active is None or active.id() == view.id() \
        else active
    reader = sublime.active_window()

    def closed(did_close):
        if not did_close:
            return V._kept(view, path, "the tab would not close")
        selection = [sheet for each in range(window.num_groups())
                     for sheet in window.selected_sheets_in_group(each)] \
            if was_multi else []
        reopened = window.open_file(path, 0, group)
        reopened.settings().set("pdf_pane_declined", True)
        window.set_view_index(reopened, group, index)
        if was_multi:
            window.select_sheets(selection
                                 + ([reopened.sheet()] if joins else []))
        if focus is not None and V.live(focus):
            window.focus_view(focus)
        elif joins and was_multi:
            # Where select_sheets leaves the keyboard varies (rig): on the
            # view he asked for, or that had it (review R3).
            window.focus_view(reopened)
        if reader is not None and reader.id() != window.id():
            reader.bring_to_front()

    view.set_scratch(True)
    with _our_close():
        view.close(closed)


# ------------------------------------------------ R-REOPEN (rev 10.1 §1.2)
#
# The tool map's step 6 (~/.claude-scratch/pdfpane/tool-map/design.md, rev
# 10.1, with rev 9's R-REOPEN and pick box): a tab's tool changes only by
# a plain close and a PdfPane open of the same file with its location's
# published tool, at the keyed tab's group, index and page, carrying its
# unwritten marks (carry_of), its identity and its password. The PDF's
# other views close first, said beforehand (his "the first option.
# Recreating is an easy task for a user"); nothing recreates them.

#: Gate verdicts.
GO, DEFER, REFUSED, SAME = "go", "defer", "refused", "same"
VIEWS_CHANGED = ("PdfPane: %s's views changed since you were asked -- "
                 "nothing was reopened")
NO_TOOL_NOW = "PdfPane: no PDF tool is found for %s now -- it stays on %s"
SAME_TOOL = "PdfPane: %s already uses %s"
WOULD_NOT_CLOSE_VIEW = ("PdfPane: the second view of %s would not close -- "
                        "nothing was reopened")
WOULD_NOT_CLOSE = ("PdfPane: %s would not close -- nothing was reopened; "
                   "PdfPane: Reload opens it again with %s")
VIEW_ONLY_NOW = ("PdfPane: %s would open with %s, which cannot write "
                 "annotations: your marks could not be saved there -- it "
                 "stays on %s")
SAVING_NOW = ("PdfPane: %s is being saved -- it reopens with %s once the "
              "save is over")
#: What a tab left out of the pick box is said to be, by its state (N5).
LEFT_OUT = {declined.CHANGED: "changed on disk",
            declined.WRITING: "being written",
            declined.RELOADING: "being read again",
            declined.GONE: "not on disk",
            "paused": "changing on disk"}


class ReopenJob:
    """One reopen as the gate passed it: the keyed tab, its Viewer then
    (V6: gate (2) re-derives both), the other views named to him, and
    where he acted (the window, the view)."""

    def __init__(self, tab, viewer, views, window=None, acted=None):
        self.tab = tab
        self.viewer = viewer
        self.views = list(views)
        self.window = window
        self.acted = acted


def reopen_views(tab):
    """The PDF's other views a reopen closes: every unkeyed view of the
    tab's buffer open in any window (his "the first option")."""
    return [other for other in V.buffer_views(tab)
            if other.id() != tab.id() and V.live(other)
            and not other.settings().get("pdf_pane_path")]


def reopen_gate(tab, viewer, named=None, ask=True):
    """R-REOPEN's gate, run before any confirmation (1), after it (2) and
    at a deferred post (3), on the UI thread: (verdict, line). Nothing is
    closed here. `named`: the views named to him (gates (2) and (3)), which
    must be exactly the ones to close now (V6). `ask`: a gate for a tab he
    acted on, whose `changed` state asks master's declined question (its
    Reload is master's reload, its Cancel leaves the tab); the pick box's
    count passes False and gets the state's words (N5), no dialog. A line
    a dialog or disk_allows said is None."""
    path = tab.settings().get("pdf_pane_path") or ""
    name = os.path.basename(path)
    if not V.live(tab) or viewer is None or V.for_view(tab) is not viewer \
            or viewer.layout is None:
        return REFUSED, VIEWS_CHANGED % name
    views = reopen_views(tab)
    if named is not None and (
            sorted(view.id() for view in views)
            != sorted(view.id() for view in named)
            or not all(V.live(view) for view in named)):
        return REFUSED, VIEWS_CHANGED % name
    if any(other.id() != tab.id() and other.settings().get("pdf_pane_path")
           for other in V.buffer_views(tab)):
        return REFUSED, "PdfPane: " + V.TWIN_REFUSAL % name
    published = V.backend_for(path)
    mine = V.tool_label(viewer.backend, path)
    if published is None:
        return REFUSED, NO_TOOL_NOW % (name, mine)
    if V.same_binary(published, viewer.backend):
        return SAME, SAME_TOOL % (name, mine)
    if V.view_only_for_marks(published, tab):
        # The coordinator's call (the review's F2): never onto a tool that
        # cannot write the marks it would carry.
        return REFUSED, VIEW_ONLY_NOW % (
            name, str(getattr(published, "name", "poppler")).capitalize(),
            mine)
    if V.semi_transient(tab):
        return REFUSED, "PdfPane: " + V.PREVIEW_REFUSAL % name
    V.fresh_state(viewer)
    state = viewer.reading_state()
    if state is not None:
        if not ask:
            return REFUSED, LEFT_OUT.get(state, state)
        viewer.disk_allows("reopen")
        return REFUSED, None
    if V.saving(tab):
        return DEFER, None
    return GO, None


def _say(line):
    """A reopen's line: the bar and the console."""
    if line:
        print(line)
        sublime.status_message(line)


def _window_number(window):
    """A window as a line names it: "window 2" (its place in Sublime's
    list), or "this window" for `here`."""
    ids = [each.id() for each in sublime.windows()]
    return "window %d" % (ids.index(window.id()) + 1) \
        if window is not None and window.id() in ids else "another window"


def _where(window, here):
    if window is not None and here is not None and window.id() == here.id():
        return "in this window"
    return "in " + _window_number(window)


def _what(views):
    """"second view", "3 other views"."""
    return "second view" if len(views) == 1 else "%d other views" % len(views)


def views_named(tab, views, here, own=True):
    """The views a reopen closes as a question names them, each with its
    window, and an open Find All panel (V7: a panel's list closes with the
    PDF's last view in its window). `own`: "its second view (...)", else
    "the second view of b.pdf (...)"."""
    name = os.path.basename(tab.settings().get("pdf_pane_path") or "")
    places = ", ".join(_where(view.window(), here) for view in views)
    said = ("its %s (%s)" % (_what(views), places) if own else
            "the %s of %s (%s)" % (_what(views), name, places))
    panels = [window for window in sublime.windows()
              if matches.panel_lists(window, tab.buffer_id())]
    if panels:
        said += "; the Find All list of %s %s closes with %s" % (
            name, " and ".join(_where(window, here) for window in panels),
            "it" if len(views) == 1 else "them")
    return said


def reopen_asked(tab, window, acted):
    """The palette's reopen of `tab` (PdfPane: Reopen with the tool now
    set): gate (1); where views would close, the confirmation and gate
    (2); then the reopen, or its deferral to the save's last post."""
    viewer = V.for_view(tab)
    verdict, line = reopen_gate(tab, viewer, ask=True)
    if verdict in (REFUSED, SAME):
        return _say(line)
    views = reopen_views(tab)
    if views:
        path = tab.settings().get("pdf_pane_path") or ""
        text = ("Reopen %s with %s?\n\nThis closes %s; its tab reopens where "
                "it is, with its unwritten marks. Its back history and undo "
                "do not stay." % (
                    os.path.basename(path),
                    V.tool_label(V.backend_for(path), path),
                    views_named(tab, views, window)))
        if not V.pdfpane_modal(tab.buffer_id(), sublime.ok_cancel_dialog,
                               text, "Reopen"):
            return              # his Cancel (a true not-now), or RETIRED
        verdict, line = reopen_gate(tab, viewer, views, ask=True)
        if verdict in (REFUSED, SAME):
            return _say(line)
    job = ReopenJob(tab, viewer, views, window, acted)
    if verdict == DEFER:
        return _defer(job)
    reopen_now(job)


#: Reopens waiting for their buffer's save to end, by buffer id (K5, N4):
#: run at a post of the save's last on_post_save, gate (3) first.
_DEFERRED = {}


def _defer(job):
    """A save of the tab's buffer is open: the reopen waits for its last
    post (reopen_after_save), which runs gate (3)."""
    path = job.tab.settings().get("pdf_pane_path") or ""
    _DEFERRED[job.tab.buffer_id()] = job
    _say(SAVING_NOW % (os.path.basename(path),
                       V.tool_label(V.backend_for(path), path)))


def reopen_after_save(buffer_id):
    """Posted at the end of the save's last on_post_save, after
    erase_save_mark (N4): the deferred reopen of that buffer, gate (3)
    first -- its dialog, if any, out of the save hook."""
    job = _DEFERRED.pop(buffer_id, None)
    if job is None:
        return
    if V.live(job.tab) and V.saving(job.tab):
        _DEFERRED[buffer_id] = job          # another save opened meanwhile
        return
    verdict, line = reopen_gate(job.tab, job.viewer, job.views, ask=True)
    if verdict == DEFER:
        _DEFERRED[buffer_id] = job
        return
    if verdict != GO:
        return _say(line)
    reopen_now(job)


def reopen_now(job):
    """R-REOPEN's steps 1-7, after a gate passed, on the UI thread, in one
    synchronous run (rev 10.1 §1.2). Every stop says its line and keeps K0:
    before step 4 (the Viewer still loaded) keep_marked_dirty; from step 5
    on _kept and keep_dirty. The new view, or None."""
    tab, viewer, views = job.tab, job.viewer, list(job.views)
    path = tab.settings().get("pdf_pane_path")
    name = os.path.basename(path)
    window = tab.window()
    new_tool = V.tool_label(V.backend_for(path), path)
    # 1. Hold.
    carry = V.carry_of(tab, viewer)
    password = viewer.held_password()
    group, index = window.get_view_index(tab)
    tab_sheet = tab.sheet()
    transient = bool(tab_sheet is not None and tab_sheet.is_transient())
    in_group = [sheet.id() for sheet in window.selected_sheets_in_group(group)]
    joins = len(in_group) > 1 and tab_sheet is not None \
        and tab_sheet.id() in in_group
    touched = [window]
    for view in views:
        other = view.window()
        if other is not None and all(other.id() != each.id()
                                     for each in touched):
            touched.append(other)
    held = V.hold_place(touched)
    acted = job.acted
    closed_ids = {view.id() for view in views}
    closed_sheets = {view.sheet().id() for view in views
                     if view.sheet() is not None}
    # 2. Buffer scratch first (K8, V1): the clones' closes ask nothing.
    tab.set_scratch(True)
    outcome = [None]

    def stop_before_viewer_goes(line):
        V.keep_marked_dirty(tab)
        _say(line)

    def close_next(did_close=True):
        # 3. The other views, each by view.close(), one after the other.
        if not did_close:
            return stop_before_viewer_goes(WOULD_NOT_CLOSE_VIEW % name)
        if views:
            view = views.pop(0)
            try:
                return view.close(close_next)
            except Exception:
                traceback.print_exc()
                return stop_before_viewer_goes(WOULD_NOT_CLOSE_VIEW % name)
        let_go()

    def let_go():
        # 4. The Viewer lets go: the find prompt's target (as on_pre_close
        # does, which will find no Viewer), then the Viewer, its lists told
        # REOPENED.
        try:
            findui.forget_view(tab)
        except Exception:
            traceback.print_exc()
        V.VIEWERS.pop(tab.id(), None)
        try:
            viewer.close(gone=listing.REOPENED)
        except Exception:
            traceback.print_exc()
        # 5. The tab.
        try:
            tab.close(closed)
        except Exception:
            traceback.print_exc()
            closed(False)

    def closed(did_close):
        if not did_close:
            # _kept keeps K0 (keep_dirty) and the carry, which never left.
            V._kept(tab, path, WOULD_NOT_CLOSE % (name, new_tool))
            return _say(WOULD_NOT_CLOSE % (name, new_tool))
        # 6. The open, inside close()'s callback (NO-LONE).
        new = V._open_pdf(window, path, transient, None, password,
                          add_to_selection=joins, keep=carry)
        outcome[0] = new
        if new is None:
            return
        # 7. Place and restore, per touched window (V3): the shared
        # helper (the take-over design 2.5).
        front = V.put_in_place(
            window, new, group, index, held, tab.id(),
            tab_sheet.id() if tab_sheet is not None else None,
            gone_ids=closed_ids, gone_sheet_ids=closed_sheets)
        if acted is not None and (acted.id() == tab.id()
                                  or acted.id() in closed_ids):
            acted_window = window       # N6: never the closed clone's
        else:
            acted_window = job.window
        for each in (front, acted_window):
            if each is not None:
                try:
                    each.bring_to_front()
                except Exception:
                    traceback.print_exc()

    try:
        close_next()
    except Exception:
        traceback.print_exc()
        if V.for_view(tab) is viewer:
            V.keep_marked_dirty(tab)
    return outcome[0]


# ----------------------------------------------- R-PICK, the pick box (§1.5)


def counted_for_pick(record):
    """The pick box's count (N5): by state only, no dialog. Each Viewer of
    the locations whose runs the pick started, loaded and awake: counted
    when gate (1) without its dialog passes (a save open counts: OK defers
    it), left out with its words when a row refuses it, and neither when
    its tool is already the published one or none is published. An asleep
    tab is named, never reopened: it wakes with the new tool; a kept tab's
    Reload attaches with it."""
    counted, left_out, seen = [], [], set()
    keys = set(record["gens"])
    for window in sublime.windows():
        for view in window.views():
            viewer = V.for_view(view)
            if viewer is None or view.id() in seen \
                    or V.location_of(viewer.path).key not in keys:
                continue
            seen.add(view.id())
            if V.sleeping(viewer):
                # It wakes with its place's tool now (R-LOOK): named, never
                # reopened.
                left_out.append((view, "%s (asleep: it opens with the new "
                                 "tool when you look at it)"
                                 % os.path.basename(viewer.path)))
                continue
            if V.backend_for(viewer.path) is None:
                continue            # no tool now: no candidate (K4)
            name = os.path.basename(viewer.path)
            if viewer.layout is None:
                left_out.append((view, "%s (still loading)" % name))
                continue
            verdict, line = reopen_gate(view, viewer, ask=False)
            if verdict in (GO, DEFER):
                counted.append(ReopenJob(view, viewer, reopen_views(view)))
            elif verdict == REFUSED and line:
                words = line[len("PdfPane: "):] \
                    if line.startswith("PdfPane: ") else line
                left_out.append((view, "%s (%s)" % (name, words)
                                 if not words.startswith(name) else words))
    return counted, left_out


def _from(counted):
    """"from Debian", "on Windows": the place of the counted tabs, when
    they are all of one; else ''."""
    keys = {V.location_of(job.viewer.path).key for job in counted}
    if len(keys) == 1:
        key = next(iter(keys))
        if key == R.NATIVE:
            return "on Windows" if sys.platform == "win32" else ""
        return "from %s" % V.location_named(key).name
    return ""


def _tool_now(job):
    """The tool `job`'s tab reopens with: its place's, named."""
    return V.tool_label(V.backend_for(job.viewer.path), job.viewer.path)


def pick_box_text(record, counted, left_out):
    """The pick box's question and its OK button's words (rev 9's box, his
    Q2): what was set, how many tabs reopen, what stays and what does not,
    the views it closes, the tabs left out (N5)."""
    n = len(counted)
    if n == 1:
        one = os.path.basename(counted[0].viewer.path)
        ask = "Reopen %s with %s now?" % (one, _tool_now(counted[0]))
        ok = "Reopen %s" % one
    else:
        places = {}
        for job in counted:
            key = V.location_of(job.viewer.path).key
            places.setdefault(key, []).append(job)
        ask = "Reopen %s now?" % " and ".join(
            "the %d open PDF%s%s with %s" % (
                len(jobs), "" if len(jobs) == 1 else "s",
                " " + _from(jobs) if _from(jobs) else "", _tool_now(jobs[0]))
            for jobs in places.values())
        ok = "Reopen %d tabs" % n
    text = ("%s. %s\n\nTheir unwritten marks and pages stay; their back "
            "history, undo and Find All lists do not." % (record["said"], ask))
    closing = [job for job in counted if job.views]
    here = sublime.active_window()
    if len(closing) == 1:
        job = closing[0]
        ok += " (closes the %s of %s)" % (
            _what(job.views), os.path.basename(job.viewer.path))
    if closing:
        text += "\n\nCloses: %s." % "; ".join(
            views_named(job.tab, job.views, here, own=False)
            for job in closing)
    if left_out:
        text += "\n\nLeft out: %s." % ", ".join(words for _view, words
                                                in left_out)
    return text, ok


def consider_pick_box(record):
    """R-PICK's box, posted from the publish that completed the pick's
    started runs (viewer._picks_due): counted by state only; none with no
    counted tab (the left-out tabs' bars say why). OK reopens each counted
    tab, its gate (2) first, in tab order per window; then the view he was
    in is focused again. Cancel is a true not-now: the bar's clause and the
    palette command still offer it."""
    counted, left_out = counted_for_pick(record)
    for _view, words in left_out:
        print("PdfPane: left out of the reopen: %s" % words)
    if not counted:
        return
    text, ok = pick_box_text(record, counted, left_out)
    here = sublime.active_window()
    acted = here.active_view() if here is not None else None
    about = (acted or counted[0].tab).buffer_id()
    # No Call 21 hold of the counted buffers (the coordinator's call, the
    # review's W): hold_focus_lost holds only a buffer in `changed`, and
    # the count admits only claimed tabs, so it could never act; the
    # modal holds its own `about` buffer as every PdfPane modal does.
    if not V.pdfpane_modal(about, sublime.ok_cancel_dialog, text, ok):
        return                  # Cancel, or RETIRED (a reload meanwhile)
    for job in counted:
        verdict, line = reopen_gate(job.tab, job.viewer, job.views,
                                    ask=True)
        if verdict in (REFUSED, SAME):
            _say(line)
            continue
        job.window, job.acted = here, acted
        if verdict == DEFER:
            _defer(job)
            continue
        reopen_now(job)
    if acted is not None and V.live(acted) and here is not None:
        here.focus_view(acted)


class PdfPaneReopenWithToolCommand(sublime_plugin.WindowCommand):
    """PdfPane: Reopen with the tool now set (R-REOPEN), for the PDF in
    front: its tab closes and opens again with the tool its location
    publishes now, its unwritten marks and page kept. It never looks
    anything up."""

    def run(self):
        window = self.window
        front = window.active_view()
        tab = V.tab_of(front) if front is not None else None
        path = tab.settings().get("pdf_pane_path") if tab is not None \
            else None
        if not path:
            return sublime.status_message(
                "PdfPane: %s works on a PDF's tab -- open one first"
                % V.REOPEN_COMMAND[len("PdfPane: "):])
        viewer = V.for_view(tab)
        if viewer is None:
            return sublime.status_message(
                "%s -- PdfPane: Reload opens it with the tool now set"
                % (declined.NOT_OPEN_FACT % os.path.basename(path)))
        if viewer.layout is None:
            return V.say_not_ready(tab)
        reopen_asked(tab, window, front)


# --------------------------------- PdfPane: Choose the tools… (the palette)
#
# The tool map's way to change a location's tool later (rev 6 §4.5-4.6,
# rev 4 §4.5's path panel, rev 9's R-PICK): a quick panel for the PDF in
# front, its location's rows for mutool, then synctex -- no Poppler row
# (his "Leave it out"). A picked or typed path is checked on a worker
# (version, and mutool's JavaScript check), then written through
# save_settings_safely into the setting R-VALUE reads for that location;
# the write re-runs the location (R-LOOK b) and the pick box follows its
# publish (R-PICK).

#: One check per (location, tool) at a time (rev 4 §4.5).
_TOOL_CHECKS = set()


def choose_rows(path):
    """The palette's rows for the PDF at `path`: (caption, act, tool),
    `act` one of "browse", "enter", "use", "clear"."""
    key, place = R.location(path)
    rows = []
    for tool in ("mutool", "synctex"):
        where = V.place_phrase(key, place)
        rows.append(("Browse for %s for %s…" % (tool, where), "browse",
                     tool))
        rows.append(("Enter the path of %s for %s…" % (tool, where),
                     "enter", tool))
        if tool == "mutool":
            use = V.cross_tool_to_pin(path)
            if use is not None:
                rows.append(("Use %s for %s" % (use[0], where), "use",
                             tool))
        setting, value = V.tool_entry(key, place, tool)
        if value:
            rows.append(("Clear %s (%s) -- search %s" % (
                setting, value, V.search_phrase(key, place, tool)),
                "clear", tool))
    return rows


class PdfPaneChooseToolsCommand(sublime_plugin.WindowCommand):
    """PdfPane: Choose the tools… for the PDF in front (see above)."""

    def run(self):
        window = self.window
        front = window.active_view()
        tab = V.tab_of(front) if front is not None else None
        path = tab.settings().get("pdf_pane_path") if tab is not None \
            else None
        if not path:
            return sublime.status_message(
                "PdfPane: Choose the tools… works on a PDF's tab -- open "
                "one first")
        rows = choose_rows(path)

        def chosen(index):
            if index < 0 or index >= len(rows):
                return              # Escape: nothing
            _caption, act, tool = rows[index]
            sublime.set_timeout(lambda: choose_act(window, path, act, tool),
                                0)
        sublime.show_quick_panel(window, [row[0] for row in rows], chosen)


def choose_act(window, path, act, tool):
    """A palette row's act, one tick after the panel closed."""
    key, place = R.location(path)
    if act == "browse":
        return browse_tool(window, path, tool)
    if act == "enter":
        return enter_tool(window, path, tool, "")
    if act == "use":
        use = V.cross_tool_to_pin(path)
        if use is not None:
            write_tool(path, tool, use[1])
        return
    if act == "clear":
        write_tool(path, tool, "")


def browse_tool(window, path, tool, why=None):
    """Browse… (rev 6 §4.6): Sublime's file dialog, from the entry's own
    folder, else the place's usual one; a pick is taken as R-VALUE reads it
    (pick_value). Agents never drive it: rows stub open_dialog."""
    key, place = R.location(path)
    if why:
        _say(why)

    def picked(chosen):
        if not chosen:
            return                  # cancelled: nothing
        if isinstance(chosen, (list, tuple)):
            chosen = chosen[0] if chosen else None
            if not chosen:
                return
        value, refused = V.pick_value(key, place, tool, chosen,
                                      typed=False)
        if refused:
            return browse_tool(window, path, tool, "PdfPane: %s" % refused)
        check_and_write(window, path, tool, value,
                        again=lambda said: browse_tool(window, path, tool,
                                                       said))
    sublime.open_dialog(picked, V.dialog_file_types(key, tool),
                        V.dialog_folder(key, place, tool))


def enter_tool(window, path, tool, typed, why=None):
    """The typed path (rev 4 §4.5): one input panel; for a PDF inside WSL
    only `/…` or that distribution's own UNC is taken (pick_value). A
    refusal opens it again with the why and the text typed."""
    key, place = R.location(path)
    caption = V.panel_caption(key, place, tool)
    if why:
        caption = "%s. %s" % (why, caption)

    def done(text):
        value, refused = V.pick_value(key, place, tool, text, typed=True)
        if refused:
            return sublime.set_timeout(
                lambda: enter_tool(window, path, tool, text, refused), 0)
        check_and_write(window, path, tool, value, again=lambda said: (
            sublime.set_timeout(lambda: enter_tool(window, path, tool, text,
                                                   said), 0)))
    sublime.show_input_panel(window, caption, typed or "", done, None, None)


def check_and_write(window, path, tool, value, again):
    """A picked or typed path checked on a worker (version, and mutool's
    JavaScript check) -- one per location and tool at a time -- then, on
    the UI thread, written (write_tool); one that does not work asks
    `again(why)`; one that could not be asked says its words."""
    key, place = R.location(path)
    busy = (key, tool)
    if busy in _TOOL_CHECKS:
        return _say("PdfPane is already checking a %s for %s"
                    % (tool, V.place_phrase(key, place)))
    _TOOL_CHECKS.add(busy)
    sublime.status_message("PdfPane: checking %s..." % value)

    def work():
        try:
            verdict, words = V.probe_tool_entry(key, place, tool, value)
        except Exception as e:
            verdict, words = R.FAILED, str(e) or e.__class__.__name__
        sublime.set_timeout(lambda: answered(verdict, words), 0)

    def answered(verdict, words):
        _TOOL_CHECKS.discard(busy)
        if verdict == R.FOUND:
            return write_tool(path, tool, value)
        if verdict == R.FAILED:
            return _say("PdfPane: %s could not be checked (%s) -- nothing "
                        "was written" % (value, words))
        again("%s is not a working %s: %s" % (value, tool, words))
    threading.Thread(target=work, daemon=True).start()


def write_tool(path, tool, value):
    """The choice written through save_settings_safely into the setting
    R-VALUE reads for the location of `path` (V.write_tool_choice); a
    mutool pick records the runs it started for the pick box (R-PICK)."""
    before = V.run_generations()
    said, unsaved, refused = V.write_tool_choice(path, tool, value)
    if refused:
        return _say("PdfPane: %s" % refused)
    # The settings callback runs inside set() in Sublime; here once more --
    # its every step compares first -- so the runs this write started are
    # known either way.
    _settings_changed()
    if tool == "mutool":
        V.record_pick(before, said)
    _say("PdfPane: %s%s" % (said, "; " + unsaved if unsaved else ""))


def _close_binary(view):
    if view.is_valid() and not view.is_dirty():
        view.close()


def turn_to(window, path, page):
    """Put a tab that has just opened on the page a caller asked for."""
    view = V.find_view(window, path) if window is not None else None
    viewer = V.for_view(view) if view is not None else None
    if view is not None and (viewer is None or viewer.layout is None):
        return V.say_own_line(view)     # L (#9, A3-2)
    if viewer is None:
        return sublime.status_message(
            "PdfPane: opened %s, but could not turn to page %s"
            % (os.path.basename(path), page))
    try:
        number = int(page)
    except (TypeError, ValueError):
        return sublime.status_message(
            "PdfPane: %r is not a page number" % (page,))
    if not 1 <= number <= viewer.n_pages():
        # goto() clamps, which is the right thing to do to the viewport and
        # the wrong thing to do silently to a caller that asked for page 400
        # of a 20-page document.
        sublime.status_message("PdfPane: %s has %d page(s)"
                               % (os.path.basename(path), viewer.n_pages()))
    # The tab it opened (the open route's own jump).
    viewer.tab_place.goto(number)


def open_at(window, path, page=None, on_ready=None, add_to_selection=False):
    """The one route into a tab: a tab already showing the document
    answers (R7), else unlock and open; then turn to `page`.

    `page` is 1-based and works whether the tab is already open or not --
    V.open_pdf calls on_ready either way -- and the jump goes on the back
    stack, so alt+left returns to where the reader was.

    `add_to_selection` goes to both opens (past the password prompt too):
    a new tab joins the active group's selection, a found one hidden in its
    group joins one selected sheet. Two callers ask it: Find All's reopen
    of a closed PDF (find-all v3.18, 4.5.4, R5), and forward search, where
    the PDF has no tab or hides in the .tex's group (openinpdf rev 3, 4.1,
    _join_wanted); off for every other caller, whose opens are unchanged.
    """

    def ready():
        if page is not None:
            turn_to(window, path, page)
        if on_ready:
            on_ready()

    # R7 (pwfocus; QF3, QF4): a tab already showing the document answers --
    # no probe, no prompt (RF-G); a locked one is his explicit act's (T3:
    # its decline cleared, asked when in front, A3-1). No tab: unlock as
    # before.
    path = os.path.abspath(path)
    found = V.find_view(window, path) if window is not None else None
    if found is not None:
        if _locked_now(found) and _our_prompt_focused(found.window(), found):
            # RFA-1: the hand-off would take the focus out of his prompt,
            # and what he types would go nowhere. Straight to the join; the
            # caller's ending still runs.
            sublime.set_timeout(ready, 0)
        else:
            # The focus first (open_pdf's hand-off), then his act's tick,
            # which then finds the tab in front.
            V.open_pdf(window, path, on_ready=ready,
                       add_to_selection=add_to_selection)
        if _locked_now(found):
            _explicit(found)
        return
    unlock(window, path,
           lambda password: V.open_pdf(window, path, on_ready=ready,
                                       password=password,
                                       add_to_selection=add_to_selection))


def prompt_password(window, path, view):
    """T2 (pwfocus): `view`'s load found `path` locked (_kept wrote it, E)
    -- ask, if that tab is the one in front. viewer.py calls this by name,
    through V._prompt_password, looked up at the call. A tab that is not
    in front is asked when it is (his decision, 2026-10-31)."""
    _front(window)


# --------------------------------------------- the password ask (pwfocus)
#
# THE RULE (design pwfocus/design.md, rev. 5): a locked tab is asked for
# its password only while it is in front and has the focus; at most one
# prompt of ours is up per window. An ask is one object, its identity the
# key every late callback is checked against (#2, #11): a result, an
# answer or a cancel that is not the latest for its tab writes nothing.

class _Ask:
    """One ask: a window, the tab, its PDF, where it is ("probing" or
    "shown"), and whether an explicit act of his owns it (T3: its refusal
    and its start speak)."""

    def __init__(self, window, view, path, explicit=False):
        self.window, self.view, self.path = window, view, path
        self.state = "probing"
        self.explicit = explicit


_SLOT = {}          # window id -> the _Ask that window's prompt is for
_CHECKING = {}      # view id -> the _Ask whose typed answer is being checked
_declined = None    # the one view id whose prompt he declined (his QF2)


def _activated(view):
    """T1 (pwfocus): an activation. For a tab (a semi-transient preview
    included), another view's decline is cleared (QF2); then `_front` runs
    one tick later (P1 a: nothing is shown inside the activation). A
    transient sheet's activation does nothing (#5). findui's note_active
    has already fed the focus record."""
    global _declined
    kind = findui.view_kind(view)
    window = view.window()
    if kind is None or window is None:
        return
    # A clone is its tab here (2.6c): looking at it does not clear its
    # tab's own decline.
    if kind == "tab" and _declined is not None \
            and _declined != V.tab_of(view).id():
        _declined = None
    sublime.set_timeout(lambda: _front(window, activation=True), 0)


def _explicit(view):
    """T3: his explicit act on a locked tab (PdfPane: Reload; PdfPane: Open
    on its document). Synchronously, before any tick (#1): its decline is
    cleared, and an ask for it already under way becomes his explicit one;
    then `_front` runs, explicit, one tick later. `view` is where he acted:
    the tab, or a clone of it (Reload there), whose tab is asked, in the
    clone's window (2.6c)."""
    global _declined
    tab = V.tab_of(view)
    if _declined == tab.id():
        _declined = None
    window = view.window()
    if window is None:
        return
    for ask in (_SLOT.get(window.id()), _CHECKING.get(tab.id())):
        if ask is not None and ask.view.id() == tab.id():
            ask.explicit = True
    sublime.set_timeout(lambda: _front(window, explicit=view), 0)




def _in_front(view, window):
    """Is a view of `view`'s tab's buffer in front of `window`: the tab, or
    a clone of it (2.6c: the tab's prompt shows while its clone is in
    front)?"""
    front = V.front_view(window)
    return front is not None and V.tab_of(front).id() == V.tab_of(view).id()


def _our_prompt_focused(window, view):
    """Is our shown prompt, the slot's, for this very tab, up with a widget
    holding `window`'s focus? From the slot and the focus record."""
    if window is None:
        return False
    ask = _SLOT.get(window.id())
    return (ask is not None and ask.state == "shown"
            and ask.view.id() == view.id()
            and findui.focused_widget(window) is not None
            and window.active_panel() == "input")


#: Locked, all four (V.locked_now; moved to viewer.py, unverified-design
#: 5: marks_unknown asks it too, and viewer.py cannot import this module).
_locked_now = V.locked_now


def _front(window, explicit=None, activation=False):
    """Decide, from the state at this moment, whether `window`'s tab in
    front is asked (the UI thread). `explicit`: the view of his explicit act
    (T3), or None. Steps (design §1): drop closed windows' records; F's stop
    (a widget holds the focus); on an activation's tick only, withdraw an
    ask whose tab is no longer this window's own active sheet; the heal
    (explicit); a join; else ask the tab in front if it is locked and not
    declined (unless explicit)."""
    live = {w.id() for w in sublime.windows()}
    for wid in [wid for wid in _SLOT if wid not in live]:
        _SLOT.pop(wid, None)
    findui.forget_closed(live)
    if window is None or window.id() not in live:
        return
    ask = _SLOT.get(window.id())
    front = V.front_view(window)
    # A clone in front is its tab's (2.6c): the tab is what is asked, in
    # this window.
    if front is not None:
        front = V.tab_of(front)
    if explicit is not None and (front is None
                                 or front.id() != V.tab_of(explicit).id()):
        # #7: his act's tab is not the one in front -- it is not asked;
        # it says its own line (L).
        return V.say_own_line(explicit)
    name = os.path.basename(front.settings().get("pdf_pane_path") or "") \
        if front is not None else ""
    if findui.focused_widget(window) is not None:
        # F's stop: a widget holds the focus -- no withdraw, no ask but an
        # explicit one, whose show is gated (#4 b). Our own prompt up for
        # the tab in front is the join.
        if front is not None and _our_prompt_focused(window, front):
            if explicit is not None:
                ask.explicit = True
                sublime.status_message(
                    "PdfPane: %s's password prompt is open below" % name)
            return
        if explicit is None:
            return
        activation = False
    if activation and ask is not None:
        sheet = window.active_sheet()
        here = sheet.view() if sheet is not None else None
        if here is None or V.tab_of(here).id() != ask.view.id():
            # Withdraw: emptied first, so the cancel it brings is not
            # current. Local to this window: no active_window() test, so a
            # window that only lost the focus keeps its prompt (RF-4c).
            _SLOT.pop(window.id(), None)
            if ask.state == "shown" and window.active_panel() == "input":
                window.run_command("hide_panel", {"cancel": True})
            ask = None
    view = front
    if view is None or not _locked_now(view):
        return
    if explicit is not None and ask is not None \
            and ask.view.id() == view.id() and ask.state == "shown" \
            and window.active_panel() != "input":
        # The heal, a belt (RF-HP found no route here): a shown ask whose
        # panel is gone is dead.
        _SLOT.pop(window.id(), None)
        ask = None
    checking = _CHECKING.get(view.id())
    if (ask is not None and ask.view.id() == view.id()) or checking:
        # The join: nothing new. An explicit act says the state it read.
        if explicit is not None:
            for under_way in (ask, checking):
                if under_way is not None:
                    under_way.explicit = True
            if ask is not None and ask.view.id() == view.id() \
                    and ask.state == "shown" \
                    and window.active_panel() == "input":
                sublime.status_message(
                    "PdfPane: %s's password prompt is open below" % name)
            elif checking is not None:
                # The tab's own line says "checking the password"
                # (say_checking): copied only where its key is unseen (F1),
                # and there the verdict's line follows the copy when the
                # check ends (viewer.end_checking_copy, N2).
                V.say_own_line(view)
        return
    if explicit is None and _declined == view.id():
        return                                  # declined (QF2)
    _ask(window, view, view.settings().get("pdf_pane_path"),
         explicit=explicit is not None)


def _ask(window, view, path, explicit=False):
    """A new ask for the tab in front: it takes the slot, and its probe runs
    once its PDF's location has answered, with that location's tool
    (V.with_backend_for; #4 c; the tool map's R-READERS). An explicit one
    says "checking X" once its probe has started (#4 a): on the tab's own
    line (say_probing, ended by _unprobe or the verdict's line), copied
    only where its key is unseen (F1)."""
    ask = _SLOT[window.id()] = _Ask(window, view, path, explicit)

    def ready():
        back = V.backend_for(path)
        if back is None:
            if _SLOT.get(window.id()) is ask:
                _SLOT.pop(window.id(), None)
            return sublime.status_message(
                "PdfPane: no renderer to open %s with"
                % os.path.basename(path))
        _probe(ask, back, None)
        # True when said: a probe that did not start has let go of the slot.
        if ask.explicit and _SLOT.get(window.id()) is ask:
            V.say_probing(view, path)
            V.say_own_line(view)

    V.with_backend_for(path, ready)


def _probe(ask, back, password):
    """One geometry() probe off the UI thread; its verdict comes back to
    _result through a delay-0 hand-off."""
    path = ask.path

    def work():
        try:
            verdict = _verdict(back, path, password)
        except SystemExit:
            # The exit's start gate or _in_scratch after the stop: end
            # silently (after the exit the API is down; after an unload this
            # generation is retired, so _let_go's timer would not run).
            return
        except BaseException:
            # _verdict's own except branch raised (F7): no verdict comes,
            # so this exit empties what the ask holds (X).
            traceback.print_exc()
            sublime.set_timeout(lambda: _let_go(ask), 0)
            return
        sublime.set_timeout(lambda: _result(ask, back, password, verdict), 0,
                            late_line=password is not None)

    try:
        threading.Thread(target=work, daemon=True).start()
    except Exception:
        # The thread did not start (F7): no verdict will come.
        traceback.print_exc()
        _let_go(ask)


def _let_go(ask):
    """X for an exit with no verdict: the slot emptied if it holds this ask,
    and his answer's check dropped if it is this one."""
    wid = ask.window.id()
    if _SLOT.get(wid) is ask:
        _SLOT.pop(wid, None)
    if _CHECKING.get(ask.view.id()) is ask:
        _CHECKING.pop(ask.view.id(), None)
        _checked(ask)
    _unprobe(ask)
    V.end_checking_copy(ask.view)


def _unprobe(ask):
    """F1: the end of say_probing's line at an exit of an ask that is not
    shown, within this generation (_let_go: a withdrawn ask's late verdict,
    a dropped one, a thread that did not start). Compare-and-erase, as
    _checked: a verdict's own line ("needs", "could not open", the Viewer's
    load) is never touched. A plugin reload mid-probe is no exit here -- the
    old generation's verdict never comes -- and the new generation's
    rebuild_views ends that line (viewer.heal_checking, N1)."""
    _end_line(ask, V.probing_line(ask.path))


def _checked(ask):
    """2b-1: the one end of say_checking's line, wherever his answer's
    check leaves _CHECKING (_result's finally, _let_go). Compare-and-erase:
    only while the tab's line is still exactly the checking line -- a line
    another writer put there since (say_locked's "needs", _kept's "could not
    open", say_missing) is never touched. A Viewer now (the password
    opened it): erased, the Viewer's "loading x.pdf..." shows. None (no
    verdict, a dropped result): the tab back at its true state, locked."""
    _end_line(ask, V.checking_line(ask.path))


def _end_line(ask, line):
    """`line` off `ask`'s tab, only while the tab's line is still exactly
    it: a Viewer now -> erased (its "loading x.pdf..." shows); none -> the
    tab back at its true state, locked."""
    view = ask.view
    if not V.live(view) or view.get_status("pdfpane_err") != line:
        return
    if V.for_view(view) is not None:
        view.erase_status("pdfpane_err")
    else:
        V.say_locked(view, ask.path)


def _result(ask, back, password, verdict):
    """X and E: a probe's verdict. Only the latest ask for the tab writes
    (#2) -- read before anything is emptied -- and only while the tab is
    open, has no Viewer and is not stuck; every exit empties what this ask
    holds, unless it was shown."""
    wid, view = ask.window.id(), ask.view
    in_slot = _SLOT.get(wid) is ask
    latest = in_slot or _CHECKING.get(view.id()) is ask
    try:
        if not latest:
            return
        if not (V.live(view) and V.for_view(view) is None
                and not V.stuck(view)):
            return
        if verdict == "needs":
            V.say_locked(view, ask.path)
            if in_slot:
                _show(ask, back, again=password is not None)
            return
        V.attach(view, password, unlockable=False, on_error=V._kept)
    finally:
        if ask.state != "shown":
            _let_go(ask)
        elif _CHECKING.get(view.id()) is ask:
            _CHECKING.pop(view.id(), None)
            _checked(ask)
        # N2: a "checking" copy posted where the key is unseen is followed
        # by the verdict's line there (or cleared).
        V.end_checking_copy(view)


def _show(ask, back, again=False):
    """The prompt, only from a latest "needs a password" verdict of the
    slot's ask: its tab in its own window, in front, locked, and no panel
    of anyone's up but an output panel (the gate). A raise is printed, and
    nothing is shown."""
    window, view = ask.window, ask.view
    name = os.path.basename(ask.path)
    # In a window that holds the tab or a clone of it (2.6c): a tab dragged
    # to another window is not asked in the one it left.
    if not any(other.window() is not None
               and other.window().id() == window.id()
               for other in V.buffer_views(view)):
        return
    if not (_in_front(view, window) and _locked_now(view)):
        return
    panel = window.active_panel()
    if findui.focused_widget(window) is not None or (
            panel is not None and not panel.startswith("output.")):
        # F or the gate, read just now: an explicit ask says so (#1, #4 b).
        if ask.explicit:
            sublime.status_message(
                "PdfPane: %s needs a password -- close the panel, then "
                "PdfPane: Reload" % name)
        return
    print("PdfPane: asking for the password to %s" % name)
    try:
        # show_input_panel is the only text prompt a package has, and it
        # does not mask (the README says so).
        sublime.show_input_panel(
            window, "%sPassword for %s:" % (
                "Wrong password. " if again else "", name), "",
            lambda text: _answered(ask, back, text), None,
            lambda: _cancelled(ask))
    except Exception:
        traceback.print_exc()
        return
    ask.state = "shown"


def _answered(ask, back, text):
    """His answer: checked by a probe with it, while the tab is locked --
    even if the ask is no longer the slot's (RF-EN's order joins it). A tab
    no longer locked at his Enter: nothing to check, and the ask lets go of
    the slot (X; review F1) -- it was "shown", and its prompt is gone."""
    if not _locked_now(ask.view):
        return _let_go(ask)
    ask.state = "probing"
    _CHECKING[ask.view.id()] = ask
    V.say_checking(ask.view, ask.path)      # 2b-1: ended by _checked
    _probe(ask, back, text)


def _cancelled(ask):
    """Escape, or any hide of our prompt. Current only while the slot holds
    THIS ask (#11): a withdraw's late cancel is not. Never closes (his
    QF1); the verdict's line stands -- unless the PDF is gone: the cancel
    reads the path (#3), and a missing file is said as attach says it."""
    global _declined
    wid = ask.window.id()
    if _SLOT.get(wid) is not ask:
        return
    _SLOT.pop(wid, None)
    view = ask.view
    if not V.live(view):
        return
    if ask.window.active_panel() is None and _in_front(view, ask.window):
        _declined = view.id()           # his QF2: until another tab, Reload
        #                                 or Open
    if not os.path.isfile(ask.path):
        V.say_missing(view, ask.path)


# --------------------------------------------------------------- internal

def _describe(view):
    """Which view a traced effect happened in, in one short phrase.

    "some other widget" was the line in the first real trace that could not
    be told apart from the find panel, so nothing here is merely counted.
    """
    if view is None:
        return "no view"
    if findui.is_find_widget(view):
        return "the find widget"
    try:
        if view.settings().get("is_widget"):
            element = view.element() if hasattr(view, "element") else None
            return "another widget (element=%r)" % (element,)
        if view.settings().get("pdf_pane"):
            return "the PDF tab"
        if view.settings().get("pdf_pane_view"):
            return "a clone of the PDF tab"
        name = view.file_name()
        return os.path.basename(name) if name else "an unnamed view"
    except Exception:
        return "a view that would not answer"


def _hexadecimal(view):
    """Is the tab's buffer loaded as Hexadecimal? Its page lines are then
    written as 0 B (R37): C-5's lower bound lets that pass. False when the
    API cannot say."""
    try:
        return view.encoding() == "Hexadecimal"
    except Exception:
        return False


def _not_ready(view, path):
    """Why this tab cannot write its marks into `path` at all, before any
    write is tried: "missing", "not open" (no Viewer: a kept clone, a
    restored tab that was not rebuilt), "loading", "password now" (the file
    turned into a password PDF under the tab: item P, unverified-design 7),
    or "changed" -- the declined state (the declined-reload rule, design
    1.3; asked only over unwritten marks, W5). None when it can try. The
    save net's order (docs/PLAN.md, "The save net, stage 1", S3)."""
    if not path or not os.path.exists(path):
        return "missing"
    viewer = V.for_view(view)
    if viewer is None:
        return "not open"
    if viewer.layout is None:
        return "loading"
    if viewer.password_now():
        return "password now"
    if viewer.disk[0] == declined.CHANGED:
        return "changed"
    return None


class PdfPaneRefuseSaveCommand(sublime_plugin.TextCommand):
    """What `save` becomes inside a PdfPane tab -- when there is nothing
    to save.

    A tab that reports a filename is a tab Sublime will happily write to,
    and what it would write is the buffer behind the phantoms -- one empty
    line per page, and the find panel's hidden line while a search is up.

    *"The document on disk is the document"* was the reason given for this
    until phase 3, and it is not true any more: a tab can hold annotations
    the reader has made and not yet committed. So this command commits them
    if there are any, and only refuses when there is genuinely nothing --
    which is still the usual case, because a reader who has marked nothing
    has nothing to write.

    `as` is what separates ctrl+s from ctrl+shift+s. Both keys were bound
    to this command with the same arguments until 2026-08-28, and run()
    could not tell them apart -- so Save As, the one gesture in the editor
    that means *do not touch the original*, performed a silent in-place
    append to the original PDF. The Save As route now never writes.

    And it starts no save it would refuse (the save net, S6): with marks
    that could not be written -- the document deleted or moved, the tab
    still loading or without its Viewer, the file read-only or held by
    another program -- the save net's status line says why and nothing is
    started, so the tab never reads clean over marks that are not in the
    file. A rename under the tab is followed first.
    """

    def run(self, edit, **kwargs):
        # In a clone, the tab's: the buffer's marks, through the tab's own
        # save (design 2.6a).
        view = V.tab_of(self.view)
        # A stuck tab (S-4, S-6): no Viewer, and its save is refused by
        # every route; the key starts none and says what to do instead.
        if V.stuck(view):
            return sublime.status_message(V.say_stuck(view))
        # A rename under the tab first, so what is judged below is the file
        # as it is called now: judged at the old name, a renamed document
        # read as "read-only" and the save it would have taken never ran.
        ours = view.settings().get("pdf_pane_path")
        name = view.file_name()
        if ours and name and V.own_name(view, name, ours) is None:
            V.follow_rename(view, name)
        # The marks a tab holds, the mirror's included: a clone handed the
        # document still loading has them there and nowhere else. And a tab
        # dirty with nothing to write (the better undo, D2, 4.4): its save
        # writes nothing and moves the save point.
        pending = V.unwritten(view)
        if pending or V.wants_dot(view):
            # A save that could not write them is not started: the tab
            # would read clean afterwards over marks that are not in the
            # file. Said on the tab instead, in the save net's own line.
            # With nothing to write, the file's writability does not
            # matter, but no save point is claimed over a missing file or
            # a loading tab (C13).
            path = view.settings().get("pdf_pane_path")
            reason = _not_ready(view, path) or (
                savenet.why_unwritable(path) if pending else None)
            if reason == "password now" and not pending:
                # Item P with nothing to write: the bar's own line, no
                # save (a save point claimed over it would be no truer).
                return sublime.status_message(
                    V.viewer_of(view)._password_line())
            if reason:
                V.set_save_status(view, reason, os.path.basename(path))
                return
            # Through Sublime's own save, not by calling the flush here:
            # on_pre_save is the hook every route runs through, and going
            # around it would mean one route that writes without the
            # diversion, its check and the mtime claim behind it.
            #
            # Without "async", so synchronous (v3.14, X): its on_post_save
            # runs inside this command, and no input runs between the
            # save's hooks (A1 measured File > Save's async gap, 27/27). The
            # read-back's Revert there reads nothing, so it is issued again
            # at this command's on_post_text_command (P21).
            #
            # QUIET (his decision 2026-12-09, "Yes, quiet ctrl+s"; nobox,
            # route A, measured on 4215 and 4213): a refused save shows no
            # "Unable to save" box -- the box was PdfPane's own hold under
            # the refusal -- and the tab stays dirty; every refusal a ctrl+s
            # can meet leaves its lasting bar line instead (_lasting). A
            # healthy save saves as before. File > Save, Save All and a
            # close's Yes reach no such argument and keep the box (PLAN).
            view.run_command("save", {"quiet": True})
            return
        sublime.status_message(
            "PdfPane: this tab is a view of the PDF, not its text -- there "
            "is nothing to save")


class PdfPaneSaveAskCommand(sublime_plugin.TextCommand):
    """ctrl+s and ctrl+shift+s in the declined state (design 1.2, v1.1
    3.4): the keymap picks this while `pdf_pane_disk_changed` is set, so the
    ask comes before anything starts. It holds NO save code -- no save, no
    prompt_save_as, no pdf_pane_refuse_save, no flush (pinned): in the call
    that shows the dialog no save exists. Reload runs reload() only, and he
    saves again after it. ctrl+s with no marks is master's "nothing to
    save" (W5). Outside the state -- a stale setting -- it erases the
    setting and says why the save cannot run, or to press the key again;
    it never starts a save. `as`: ctrl+shift+s."""

    def run(self, edit, **kwargs):
        save_as = bool(kwargs.get("as"))
        view = V.tab_of(self.view)
        viewer = V.for_view(view)
        path = view.settings().get("pdf_pane_path") or ""
        if viewer is not None and viewer.password_now():
            # Item P: no dialog whose Reload would fail again -- the save
            # line with marks, the bar's own without.
            if V.unwritten(view):
                V.set_save_status(view, "password now",
                                  os.path.basename(path))
            else:
                sublime.status_message(viewer._password_line())
            return
        if viewer is None or viewer.disk[0] != declined.CHANGED:
            for other in V.buffer_views(view):
                other.settings().erase("pdf_pane_disk_changed")
            reason = _not_ready(view, path) if V.unwritten(view) else None
            if reason and reason != "changed":
                V.set_save_status(view, reason, os.path.basename(path))
                return
            sublime.status_message(
                "PdfPane: press %s again" % ("ctrl+shift+s" if save_as
                                             else "ctrl+s"))
            return
        marks = V.unwritten(view)
        # A tab dirty with nothing to write gets the same Reload ask (B10):
        # never "nothing to save" beside a dot.
        if not marks and not save_as and not V.wants_dot(view):
            sublime.status_message(
                "PdfPane: this tab is a view of the PDF, not its text -- "
                "there is nothing to save")
            return

        def answer(ok):
            if ok and not viewer._closed \
                    and viewer.disk[0] == declined.CHANGED:
                viewer.reload()

        V.pdfpane_modal(view.buffer_id(), sublime.ok_cancel_dialog,
                        declined.save_ask_text(path, bool(marks), save_as),
                        "Reload", reload_ask=True, answer=answer)


class PdfPaneRefuseSaveWindowCommand(sublime_plugin.WindowCommand):
    """The same refusal, for the window-command route."""

    def run(self, **kwargs):
        sublime.status_message(
            "PdfPane: this tab is a view of the PDF, not its text -- there "
            "is nothing to save")


class PdfPaneTouchCommand(sublime_plugin.TextCommand):
    """Internal: one change Sublime counts, the text left as it was -- an
    insert and its erase at the end (save net v3.10, keep_marked_dirty)."""

    #: Run by name by the live generation's own code, and it touches no
    #: state of a generation: stop_commands leaves it running (F1 of the
    #: modal-retired review), as Sublime may route it to an old instance.
    generation_free = True

    def run(self, edit):
        end = self.view.size()
        self.view.insert(edit, end, "\n")
        self.view.erase(edit, sublime.Region(end, end + 1))


class PdfPaneReplaceCommand(sublime_plugin.TextCommand):
    """Internal: fill a buffer. Not meant for the palette -- a TextCommand is
    the only way a plugin may write to a view."""

    #: Run by name by the live generation's own code, and it touches no
    #: state of a generation: stop_commands leaves it running (F1 of the
    #: modal-retired review), as Sublime may route it to an old instance.
    generation_free = True

    def run(self, edit, text):
        self.view.replace(edit, sublime.Region(0, self.view.size()), text)


class PdfPaneSpliceCommand(sublime_plugin.TextCommand):
    """Internal: replace a..b of a PdfPane buffer, and nothing else.

    pdf_pane_replace stays for writing the whole buffer. This is for the
    host line of the native find panel, which changes on every keystroke:
    a splice leaves every phantom where Sublime has moved it (docs/PLAN.md,
    item 1, step 0, item 19), where a rewrite would re-establish them all.
    viewer.Viewer._splice is the caller, and keeps its cached points in
    step. Read-only is lifted for the edit alone, as write_buffer() does.
    """

    #: Run by name by the live generation's own code, and it touches no
    #: state of a generation: stop_commands leaves it running (F1 of the
    #: modal-retired review), as Sublime may route it to an old instance.
    generation_free = True

    def run(self, edit, a, b, text):
        view = self.view
        # Refused, not clamped: a region past the end means the caller's
        # picture of the buffer is wrong, and writing somewhere near it
        # would hide that. Viewer._splice sees the size did not move, and
        # the buffer is rewritten.
        if not 0 <= a <= b <= view.size():
            print("PdfPane: refused a splice of %r..%r in a buffer of %d "
                  "characters" % (a, b, view.size()))
            return
        view.set_read_only(False)
        try:
            view.replace(edit, sublime.Region(a, b), text)
        finally:
            view.set_read_only(True)


class PdfPaneMatchesWriteCommand(sublime_plugin.TextCommand):
    """Internal: one write of Find All's list (core/matches.py, design 0.5):
    `text` appended at the panel's end, or with `clear` in place of all of
    it, or with `span`, [begin, end], in place of that (the header, after
    a rename: 0.1's path mover), or with `edits`, [begin, end, text] runs
    in place of those (the link runs, 8.2). The caller lifts read-only around it and
    clears the undo stack."""

    #: Run by name by the live generation's own code, and it touches no
    #: state of a generation: stop_commands leaves it running (F1 of the
    #: modal-retired review), as Sublime may route it to an old instance.
    generation_free = True

    def run(self, edit, text, clear=False, span=None, edits=None):
        view = self.view
        if edits is not None:
            # Link runs, each [begin, end, text] the same length as what it
            # replaces (8.2), so no offset moves; last first all the same.
            for begin, end, run in sorted(edits, reverse=True):
                view.replace(edit, sublime.Region(begin, end), run)
            return
        if clear:
            view.replace(edit, sublime.Region(0, view.size()), text)
        elif span is not None:
            view.replace(edit, sublime.Region(span[0], span[1]), text)
        else:
            view.insert(edit, view.size(), text)


class PdfPaneMatchesFreezeCommand(sublime_plugin.TextCommand):
    """Internal: a results tab's freeze (core/matches.py, design 4.5.4,
    C47): `text` inserted at each of `points`, last first, in this one
    command, so outlines, links and the caret move with the text [rig:
    RT9]. The caller lifts read-only around it and clears the undo
    stack."""

    #: Run by name by the live generation's own code, and it touches no
    #: state of a generation: stop_commands leaves it running (F1 of the
    #: modal-retired review), as Sublime may route it to an old instance.
    generation_free = True

    def run(self, edit, points, text=" (old)"):
        for point in sorted(points, reverse=True):
            self.view.insert(edit, point, text)


class PdfPaneMatchesPutBackCommand(sublime_plugin.TextCommand):
    """Escape in a results tab with an anchor held: the PDF put back where
    it was before the list moved it; the tab stays (4.5.3, C29). Bound on
    setting.pdf_pane_matches_tab, pdfpane_matches_anchor and no panel
    visible, so otherwise Escape is Sublime's own."""

    def run(self, edit):
        matches.put_back(self.view)

    def is_enabled(self):
        return True


class PdfPaneMatchesFollowCommand(sublime_plugin.TextCommand):
    """Enter, keypad Enter and the double-click in Find All's list: the
    row under the caret, followed into its PDF (design 4.3, 4.4)."""

    def run(self, edit):
        matches.follow(self.view)

    def is_enabled(self):
        return True


class PdfPaneMatchesOpenCommand(sublime_plugin.TextCommand):
    """A double-click on a found source link in Find All's list: its .tex
    opened at the line found (design 8.2, v3.13). The hook swaps the
    double-click's second press for this; `index` is the link's row."""

    def run(self, edit, index):
        matches.open_link(self.view, index)

    def is_enabled(self):
        return True


class PdfPaneMatchesEscapeCommand(sublime_plugin.TextCommand):
    """Escape in Find All's panel: the PDF put back where it was before
    the list moved it, and the panel closed (4.4, U6). Bound on
    setting.pdf_pane_matches_panel, which the results tab never carries."""

    def run(self, edit):
        if not matches.escape(self.view):
            window = self.view.window() or sublime.active_window()
            if window is not None:
                window.run_command("hide_panel", {"cancel": True})

    def is_enabled(self):
        return True


class PdfPaneMatchesHandoffCommand(sublime_plugin.TextCommand):
    """A find key pressed in Find All's panel (4.3, L28, C20): the keyboard
    goes to the list's PDF view, and there the key's own PdfPane command
    runs -- `command` with `args`, a window command when `window`."""

    def run(self, edit, command, args=None, window=False):
        matches.handoff(self.view, command, args, window)

    def is_enabled(self, command=None, args=None, window=False):
        return True


# ------------------------------------------------------------------ opening

OPEN_ENTRY, TEXT_ENTRY = "open", "text"


def side_bar_row(window, path):
    """Design 2.5's rows, by this PDF's state in this window: this window's
    keyed view first, then a plain one. A PDF open only in another window is no
    view here (P9). Each entry's is_visible and its run both read this, so what
    a menu offered is judged again when it is picked (W1, W16)."""
    keyed = V.find_here(window, path)
    if keyed is not None:
        if V.stuck(keyed):
            return "stuck"
        if not V.may_close(keyed):
            return "locked, marked" if _locked_now(keyed) else "marked"
        if not V.alone_on_buffer(keyed):
            return "locked, shared" if _locked_now(keyed) else "shared"
        return "locked" if _locked_now(keyed) else "keyed"
    plain = V.viewing_here(window, path)
    if any(not view.is_loading() for view in plain):
        return "sublime"
    return "no view"


def side_bar_entries(window, path, auto=None):
    """The entries `path` offers: the table of design 2.5. A marked tab offers
    nothing: to_sublime's road would close a working Viewer (V._kept)."""
    if auto is None:
        auto = V.settings().get("auto_open_pdfs", True)
    row = side_bar_row(window, path)
    if row == "no view":
        return {TEXT_ENTRY} if auto else {OPEN_ENTRY}
    if row == "keyed":
        return {TEXT_ENTRY} if auto else set()
    if row == "locked":
        return {TEXT_ENTRY, OPEN_ENTRY} if auto else {OPEN_ENTRY}
    if row in ("locked, marked", "locked, shared", "sublime"):
        return {OPEN_ENTRY}
    return set()


def why_not(window, path, entry):
    """Why `entry` cannot act on `path`: the line a `run` that finds nothing says,
    never a silent click, and true for the entry that was picked."""
    name = os.path.basename(path)
    row = side_bar_row(window, path)
    if row == "stuck":
        return "PdfPane: %s has a save that cannot finish -- see its tab" % name
    if entry == OPEN_ENTRY:
        if row == "no view":
            return ("PdfPane: %s is not open -- Sublime opens it, and PdfPane "
                    "takes it from there" % name)
        return "PdfPane: %s has its PdfPane tab already" % name
    if row == "marked":
        return ("PdfPane: %s has a mark not yet written -- save it or undo it "
                "first" % name)
    if row == "locked, marked":
        return ("PdfPane: %s needs its password before its mark can be written "
                "-- PdfPane: Reload asks for it" % name)
    if row in ("shared", "locked, shared"):
        return "PdfPane: %s has another view open -- close that first" % name
    if row == "sublime":
        return "PdfPane: %s is in Sublime's own view already" % name
    if row == "no view":
        return ("PdfPane: auto-open is off, so %s opens as Sublime opens it"
                % name)
    return ("PdfPane: auto-open is off, and %s has its PdfPane tab -- PdfPane: "
            "Open as Text gives it back" % name)


class PdfPaneOpenCommand(sublime_plugin.WindowCommand):
    """Open a PDF.

    Reached from the palette (no arguments), the side bar (`files`), the tab
    context menu (`group`/`index`, supplied by Sublime) and other plugins
    (`path`, and `page` with it). With nothing to go on it offers the active
    file, then asks.

    `page` is a 1-based page number, and it is an argument because Sublime's
    own convention cannot carry one: open_file's ENCODED_POSITION encodes
    "file:row:col" and a PDF page is neither a row nor a column. It applies
    to every file in the call, which only matters if a caller passes several.
    """

    def run(self, path=None, files=None, paths=None, group=-1, index=-1,
            page=None):
        targets = self._targets(path, files, paths, group, index)
        if targets and path is None and page is None and (files or paths):
            # The side bar's: exactly those in its cell, judged again (W16).
            named = targets
            targets = [name for name in named
                       if OPEN_ENTRY in side_bar_entries(self.window, name)]
            if not targets:
                return sublime.status_message(
                    why_not(self.window, named[0], OPEN_ENTRY))
        if targets:
            for name in targets:
                if path is None:
                    self._open_named(name, page)
                else:
                    open_at(self.window, name, page)
            return

        view = self.window.active_view()
        # A Split View clone of a PdfPane tab is the PDF open here already:
        # said, and the focus stays where he is (2.6c: R7 used to jump it
        # to the tab). The tab itself goes on to R7, as before.
        tab = V.live_keyed(view) if view is not None else None
        if tab is not None and tab.id() != view.id():
            if _locked_now(tab):
                # T3 there too (C1): Open on a locked tab's document asks,
                # in the clone's window, as Reload in the clone does.
                return _explicit(view)
            return sublime.status_message(
                "PdfPane: %s is open here" % os.path.basename(
                    tab.settings().get("pdf_pane_path") or ""))
        current = view.file_name() if view else None
        if current and current.lower().endswith(".pdf"):
            self._open_named(current, page)
            return
        start = os.path.dirname(current) if current else ""
        sublime.show_input_panel(
            self.window, "PDF path:", start + os.sep if start else "",
            lambda p: open_at(self.window, os.path.expanduser(
                os.path.expandvars(p.strip().strip('"'))), page),
            None, None)

    def _open_named(self, name, page):
        """The entry names a PDF (design 2.4): a clean Sublime view of it here
        becomes its tab, in place, the probe's prompt first so Escape leaves
        the bytes and the keyboard alone. Anything else opens as today. A page
        is a forward search's: as today too."""
        window = self.window
        if page is not None:
            return open_at(window, name, page)
        closing = V.drop_preview_clones(window, name)
        if V.plain_view(window, name, closing) is None:
            return open_at(window, name)

        def proceed(password):
            # A probe may have taken a while, and a prompt longer.
            plain = V.plain_view(window, name, closing)
            if plain is None:
                return V.open_pdf(window, name, password=password)
            plain.settings().erase("pdf_pane_declined")
            V.focus_keeping_selection(window, plain)    # 084
            take_over(plain, name, password)

        unlock(window, name, proceed)

    def is_visible(self, path=None, files=None, paths=None, group=-1, index=-1,
                   page=None):
        # `page` is accepted and ignored here: Sublime hands is_visible the
        # same argument dict as run(), and an unexpected key is a TypeError
        # that hides the entry rather than showing it.
        #
        # In a menu the entry should only appear over a PDF; in the palette
        # (no arguments at all) it is always available.
        #
        # "supplied" is not "truthy": the side bar hands over files=[] when a
        # FOLDER is selected, and an empty list is falsy, so the old test
        # read that as "no arguments, this is the palette" and offered
        # "Open in PdfPane" on every directory in the tree.
        supplied = (path is not None or files is not None
                    or paths is not None
                    or (group is not None and group >= 0))
        if supplied:
            if path is None and not files and not paths \
                    and not self._tab_offers(group, index):
                return False
            targets = self._targets(path, files, paths, group, index)
            if path is None and (files or paths):
                return any(OPEN_ENTRY in side_bar_entries(self.window, name)
                           for name in targets)
            return bool(targets)
        return True

    def _tab_offers(self, group, index):
        """The tab menu: on a Sublime view of a PDF, or a locked tab. A loaded
        PdfPane tab has nothing to open (design 2.5)."""
        tab = self._tab(group, index)
        if tab is None:
            return False
        return _locked_now(tab) or (not tab.settings().get("pdf_pane_path")
                                    and V.for_view(tab) is None)

    def _targets(self, path, files, paths, group, index):
        names = []
        if path:
            names.append(path)
        for supplied in (files, paths):
            if supplied:
                names.extend(supplied)
        if not names and group is not None and group >= 0:
            tab = self._tab(group, index)
            if tab is not None and tab.file_name():
                names.append(tab.file_name())
        return pdf_files(names)

    def _tab(self, group, index):
        try:
            return self.window.views_in_group(group)[index]
        except (IndexError, TypeError, ValueError):
            return None


class PdfPaneOpenAsTextCommand(sublime_plugin.WindowCommand):
    """*Open as Text* (design 2.5), Sublime's own view of a PDF. From the side bar
    (`files`) by the table; from the palette (no arguments) on the PDF tab in
    front, whatever auto-open says: a palette lists everything, and it is also
    the way to the bytes from a kept tab."""

    def run(self, files=None):
        window = self.window
        if files is None:
            view = window.active_view()
            name = view.file_name() if view else None
            if not name or not name.lower().endswith(".pdf"):
                return sublime.status_message(
                    "PdfPane: Open as Text needs a PDF tab in front")
            named, auto = [name], True
        else:
            named, auto = pdf_files(files), None
        targets = [name for name in named
                   if TEXT_ENTRY in side_bar_entries(window, name, auto)]
        if named and not targets:
            return sublime.status_message(
                why_not(window, named[0], TEXT_ENTRY))
        for name in targets:
            self._as_text(name)

    def _as_text(self, name):
        window = self.window
        V.drop_preview_clones(window, name)
        keyed = V.find_here(window, name)
        if keyed is not None:
            return to_sublime(keyed, keyed.settings().get("pdf_pane_path"),
                              asked=True)
        # No view yet: Sublime's own open, its on_load told to leave it (P4).
        window.open_file(name).settings().set("pdf_pane_declined", True)

    def is_visible(self, files=None):
        if files is None:
            return True
        return any(TEXT_ENTRY in side_bar_entries(self.window, name)
                   for name in pdf_files(files))


class PdfPaneDisableAutoOpenCommand(sublime_plugin.ApplicationCommand):
    """Referenced from the no-renderer message, so it has to exist as a
    command and not only as a quick-panel entry."""

    def run(self):
        disable_auto_open()

    def is_enabled(self):
        return bool(V.settings().get("auto_open_pdfs", True))


# Sublime's font-size commands, and what they should mean inside a PdfPane
# tab. Intercepting the commands rather than binding the keys is what makes
# zoom work on every keyboard layout: ctrl+= does not exist unshifted on a
# German layout, ctrl++ is already taken by increase_font_size, and the key
# names differ per layout anyway. It also picks up ctrl+scroll, which Sublime
# routes through the same commands, so the mouse gesture every PDF reader has
# starts working without a mousemap.
#
# The editor's font does not reach the tab at all: the package's `PdfPane
# Pages.sublime-settings`, the shield, gives the page syntax its own
# `font_size` and `font_face` (inline pages: 11, the platform's default
# face), a layer after his Preferences and a project's. The
# interception stays because ctrl+wheel is the reader's zoom, which every
# PDF reader has; let through, Sublime's font commands would change the
# global Preferences' font_size, which that layer beats, so they would do
# nothing visible in the tab. (A per-view font_size -- the console, another
# plugin -- does beat the layer: Sublime's behaviour, no guard.)
_FONT_COMMANDS = {
    "increase_font_size": {"factor": 1.25},
    "decrease_font_size": {"factor": 0.8},
    "reset_font_size": {"fit": True},
}


# A PdfPane tab reports the PDF as its file name, so ${file} bindings work --
# and so Sublime believes the buffer belongs to that path. The buffer is one
# line per page, so saving it would replace the reader's PDF with a few bytes
# of empty lines and, while a search is up, the find panel's hidden line.
# These two never reach it.
#
# save_all is deliberately NOT in this list, and the reason changed with
# phase 3. It used to be "a scratch view never reports as dirty, so save_all
# cannot reach us"; a tab holding unsaved annotations is NOT scratch and is
# exactly what save_all picks up. That is now the wanted behaviour rather
# than an accident: save_all should commit them, and it reaches on_pre_save
# like every other route. What has not changed is why it is not intercepted
# -- refusing it would refuse to save someone's actual work because a PDF
# tab happened to be focused.
# `prompt_save_as` is NOT here, since 2026-08-29. It was, while Save As
# could only have written the page-number buffer; it now writes an annotated
# copy through on_pre_save, so refusing it would refuse the feature. `save`
# stays: what it means is "write this buffer to that path", and that path is
# the reader's document.
_SAVE_COMMANDS = ("save",)

# Undo and redo, which mean the reader's own marks in a PdfPane tab.
#
# ALWAYS intercepted there, even with nothing to undo, and that is a guard
# as much as a feature: the buffer behind the phantoms is written by
# pdf_pane_replace and pdf_pane_splice, so Sublime's own undo would take it
# back to whatever it was before -- and the phantoms hang off its lines.
# "Nothing to undo" is the right answer and the safe one.
#
# The keys do not come through here since 2026-12-07: every undo and redo
# key of Sublime's Default keymaps is bound to pdf_pane_undo_mark /
# pdf_pane_redo_mark in a PdfPane tab (the keymaps), because Sublime runs a
# key's command only while it is enabled and its redo and soft_redo are
# disabled there -- the key never reached this swap (the undo rig, P07,
# P10). What still comes here: Edit > Undo and Redo, measured to reach
# on_text_command (the undo rig, W28, 4215 and 4213), and a key of his
# bound to Sublime's own commands. Should any route still reach Sublime's
# own undo and take back a splice of the host line, the buffer is repaired
# by ensure_buffer() whatever route did it, and the rewrite leaves no host
# line (write_buffer resets it). Not by the size alone: an undone splice of
# the same length keeps it, so buffer_is_ours() reads the host line's text
# as well.
_UNDO_COMMANDS = ("undo", "soft_undo")
_REDO_COMMANDS = ("redo", "soft_redo", "redo_or_repeat")

# What Sublime's find panel and its keys can start that means nothing over
# a buffer holding one line per page. They cannot be greyed -- no API
# reaches panel chrome -- so they say what they cannot do, which is the
# closest thing to a disabled button available here. find_next, find_prev
# and find_all are not replaced at all since B' (docs/PLAN.md, item 1, step
# 5): they run, land on the find panel's hidden line, and findui.landed()
# hears them.
_FIND_UNSUPPORTED = {
    "find_under": "Find Under, which needs a text selection",
    "find_under_prev": "Find Under, which needs a text selection",
    "find_under_expand": "Quick Add Next, which needs a text selection",
    "find_under_expand_skip": "Quick Skip Next, which needs a text selection",
    "slurp_find_string": "Use Selection for Find, which needs a text "
                         "selection",
    # These are rendered as "PdfPane: %s" by the replacement commands, so
    # they do not say the name again (2026-09-23, with NOTHING_TO_REPLACE).
    "replace_next": "Replace -- this is a reader",
    "replace_all": "Replace All -- this is a reader",
}
# Find All Under -- alt+f3, ctrl+super+g on macOS -- is not refused: in a
# PDF tab it searches the find field's query from the FIRST page and walks
# to its first match, as F3 does: from a live search's current match; with
# none, from the old match's place after a reload (D1b; escape putting back
# no match after it included), else from the search's start page (a Find
# All on a new query, escape putting back no match); from the reader's page
# for a new search (his decision (b), 2026-09-13; findui.act's "first"). The
# key is bound in a PDF tab; this hook is the net for the key with the focus
# in the find field. Find All, the count, stays on the panel's button and in
# the palette. From the Find menu these were taken to reach no hook
# (measured only for File > Save on 4200; on 4213 the rig saw Find Next,
# Quick Find, Quick Find All, Quick Add Next and Replace... reach a
# pre-hook, the rest of the menu is unmeasured there): where they land,
# the decoder reads them by position -- several regions are Find All,
# anything else goes through rule 10.

# The replace panel over a PdfPane tab: the find panel instead (step 6).
# The Find menu's Replace... reaches the pre-hook on 4213 and is swapped
# like the key (the rig, 2026-10-10), and the tab is read-only either way,
# so the replace panel's buttons change nothing.
NOTHING_TO_REPLACE = "PdfPane: this is a reader; nothing to replace"

# And the other door into the same swap (his call, 2026-09-23: "swap"): a
# replace or incremental find panel already up when a PDF tab becomes the
# find panel's target (findui._swap_panel, findui.FOREIGN_PANELS, which
# says why find in files is not one of them). The reader did
# not press anything here -- they clicked a tab -- so the message says what
# happened as well as why, and it is said on the same keyed status for the
# same reason: the park is described over the transient line a tick later.
SWAPPED_FOR_FIND = ("PdfPane: that panel cannot search a PDF page; the find "
                    "panel took its place")

# What Sublime would do to the buffer behind the pages, answered in a
# PdfPane tab instead (step 6). The fold commands would unfold the find
# panel's hidden line, or fold what is not ours; they do nothing. Copy and
# cut would put that line on the clipboard -- Sublime copies the whole line
# when nothing is selected, and the park over the decoys is a selection;
# they leave the clipboard alone and say what copies text here. Edit >
# Copy from the menu is taken to reach no hook (unmeasured on 4213, where
# the Find menu's measured rows do reach one) and then still copies the
# line: accepted, because the caret has to stay where it is for the menu's
# Find Next to land in the next set.
# The fold commands are every one Sublime's default keymaps bind (its
# Default package, checked 2026-09-13), so from the keys nothing folds or
# unfolds in a PdfPane tab. Edit > Code Folding from the menu is taken to
# reach no hook too (unmeasured on 4213).
_FOLD_COMMANDS = ("fold", "unfold", "unfold_all", "fold_by_level",
                  "fold_tag_attributes")
_COPY_COMMANDS = ("copy", "cut")
NOTHING_SELECTED = ("PdfPane: Nothing is selected on the page; right-click "
                    "a word to copy a sentence or paragraph")


class _Gap:
    """G' (v3.14): one buffer's open saves, from the keyed view's
    on_pre_save to the buffer's last on_post_save -- the gap between them,
    and everything its finish needs. Kept in V.SAVES, by buffer id.

    Every on_pre_save of a view of the buffer counts one entry, and every
    on_post_save takes one off (R1: each pre has its post, the same buffer,
    15/15). The keyed view's pre does the work -- divert and flush, IX's
    refusal, the T-child, or the Save As copy -- and records it here; every
    other pre only protects. The finish runs once, at the last post, when no
    write of the buffer can still come."""

    def __init__(self):
        self.entries = 0        # pres not yet posted
        self.keyed = None       # the id of the view whose pre did the work
        self.kind = None        # "diverted", "held", "refused" or "save as"
        self.pdf = None         # the document the work is for
        self.decoy = None       # a diverted save's temp file
        self.holds = []         # IX's handles, each in at once (G rule 6)
        self.save_as = None     # (target, ours, the finished copy, existed,
        #                          the buffer's text Sublime is to write,
        #                          whether it is loaded as Hexadecimal,
        #                          the PDF's size as the copy began)
        self.went_over = False  # C-4: the copy went over its target
        self.byte_copy = None   # WS-3: the PDF as it was at the pre, kept
        #                         beside a whole copy until the post
        self.byte_copy_kept = False  # WS-7: kept and named, not deleted
        self.said = False       # C-6: a Save As outcome's line was said
        self.reason = None      # a refusal's cause, as its line names it
        self.adopted = None     # (view id, password) of a view the pre
        #                          adopted (C-60), attached at the post
        self.skipped = []       # ids of keyed views rebuild_views passed
        #                          by while this was open, attached at the
        #                          last post (D-4''')
        self.ours = True        # the declined-reload rule (1.5): every pre
        #                          counted here was one our own ask caused;
        #                          one of his makes the save his (V9-6)
        self.saving_as = False  # the work was a Save As's (1.3's kind)
        self.lost = True        # every pre of his here came from a quiet
        #                          focus-lost saver (Default's), 1.5 Call 18
        self.deactivated = False  # a deactivation of the buffer's view came
        #                          while it was open: Sublime's own
        #                          focus-loss save (Call 18)
        self.left_target = None  # (reason, path): the last Save As left
        #                          its target unwritten, and its save line
        #                          said why (Option S, _save_as_carry)
        self.no_write = False   # a save with nothing to write, its tab
        #                          ready: its post moves the save point
        #                          (the better undo, D2, 4.3)
        self.owe = None         # the view whose pre was ours, from a loud
        #                          saver: owed U if the save is refused
        #                          (Call 20)
        # The write-nothing warning (batch 1 item 1, D-1): what the keyed
        # pre left, read at the last post (_check_overwritten).
        self.is_document = False  # `pdf` is the document (not C-9's or
        #                          _refuse_unrecognised's foreign name)
        self.text = None        # the buffer's text as the pre left it:
        #                          what Sublime writes (the Save As's too)
        self.hexed = False      # the tab is loaded as Hexadecimal (R37)
        self.before = None      # file_state of the document after the
        #                          flush; None: missing, a stat error, or
        #                          the buffer not page lines (no claim)
        self.flushed = 0        # write_pending's count (removed + changed
        #                          + added) the flush wrote into it
        self.landed = None      # a Save As: True or False from the post's
        #                          only_page_lines read of the target; None
        #                          when that read raised (or never ran)


#: Close Selected Tabs (`close_selected`): window id -> (view id, buffer
#: id) of every view its window listed at on_window_command.
_CLOSE_SELECTED = {}


def _close_selected_seen(window):
    """on_window_command('close_selected'): the views its window lists now,
    by ids -- a closed view can be invalid by the post-command, its
    buffer_id() then no longer its own."""
    if window is None:
        return
    try:
        _CLOSE_SELECTED[window.id()] = [
            (view.id(), view.buffer_id())
            for view in window.views(include_transient=True)]
    except Exception:
        traceback.print_exc()


def _close_selected_gone(window):
    """on_post_window_command('close_selected'): the views it closed, as
    (view id, buffer id) -- those its window listed at on_window_command
    that no window lists now. Close Selected Tabs fires no on_pre_close and
    no on_close; by its post-command the views it closed are out of every
    window.views(), window() None, is_valid() still True or already False
    (closesel rig, 4215 + 4213), so listing is the test, not is_valid()."""
    seen = _CLOSE_SELECTED.pop(window.id(), None) if window is not None \
        else None
    if not seen:
        return []
    listed = {view.id() for each in sublime.windows()
              for view in each.views(include_transient=True)}
    return [pair for pair in seen if pair[0] not in listed]


class PdfPaneListener(sublime_plugin.EventListener):

    def on_new_buffer(self, buffer):
        """A PDF opened natively is taken over before Sublime reads it (the
        take-over design 2.1 (1)): only noted and posted here."""
        new_buffer(buffer)

    def on_init(self, views):
        """R-START: Sublime's start hands every listener the views read
        before it listened (sublime_plugin.on_init), once; a later load
        never reaches this listener (its module is core.pdfpane)."""
        start_claims(views)

    def on_text_command(self, view, command_name, args):
        # `or active_window()`, the same fallback run() carries: the view
        # handed to this hook for a find-panel press is the WIDGET, and a
        # widget does not always report a window of its own. Without it,
        # _find_instead returned None on its first line and the trace could
        # not tell "the hook was never called" from "the hook was called
        # with no window".
        # I2 (15g): a survivor of a tab closed without a hook takes the
        # document over at its first command, before the command is read:
        # its ctrl+s, Sublime's own `save` until now, is then PdfPane's.
        V.adopt_survivor(view)
        window = (view.window() if view is not None else None) \
            or sublime.active_window()
        self._seen(window, "on_text_command", command_name)
        # A close command opens its window's close scope (the
        # declined-reload rule, 1.5): the ask's own state, nothing more.
        V.close_hook(window, command_name)
        # His action in a PdfPane tab ends the undo bubble (8.4).
        V.his_command(view, command_name)
        self._find_passing(window, command_name, args, view)
        instead = self._matches_instead(view, command_name, args)
        if instead is not None:
            return instead
        refuse = self._refuse_save(view, command_name, "pdf_pane_refuse_save")
        if refuse is not None:
            return refuse
        instead = self._undo_instead(view, command_name)
        if instead is not None:
            return instead
        instead = self._buffer_instead(view, command_name)
        if instead is not None:
            return instead
        instead = self._find_instead(window, view, command_name,
                                     "pdf_pane_find_unsupported",
                                     "pdf_pane_find_first")
        if instead is not None:
            return instead
        return self._zoom_instead(view, command_name, "pdf_pane_zoom")

    def on_window_command(self, window, command_name, args):
        # A window command may only be replaced by another window command, so
        # this hands back the wrapper rather than the TextCommand itself.
        view = window.active_view() if window else None
        self._seen(window, "on_window_command", command_name)
        V.close_hook(window, command_name)
        project_command(window, command_name, post=False)
        if command_name == "focus_side_bar":
            side_bar_keys(window, True)             # R6
        if command_name == "close_selected":
            _close_selected_seen(window)
        self._find_passing(window, command_name, args, view)
        refuse = self._refuse_save(view, command_name,
                                   "pdf_pane_refuse_save_window")
        if refuse is not None:
            return refuse
        instead = self._replace_instead(window, view, command_name, args)
        if instead is not None:
            return instead
        instead = self._find_instead(window, view, command_name,
                                     "pdf_pane_find_unsupported_window",
                                     "pdf_pane_find_first_window")
        if instead is not None:
            return instead
        return self._zoom_instead(view, command_name, "pdf_pane_zoom_window")

    @staticmethod
    def _matches_instead(view, command_name, args):
        """A double-click in Find All's list (4.3, 8.2): its second press
        arrives as drag_select {"by": "words"} from the list's view, and
        the first, an ordinary click, has moved the caret and previewed
        [rig: R4]. On a found link -- the press's point in its underline --
        it opens the link's source; anywhere else it follows the row
        [rig: Q-LC: swapped, the command runs once and nothing ends
        selected]. The first press is never swapped: a single click on a
        link only moves the caret (his answer, v3.13)."""
        if command_name == "drag_select" and view is not None \
                and (args or {}).get("by") == "words" \
                and view.settings().get(matches.SETTING):
            index = matches.link_at(view, (args or {}).get("event"))
            if index is not None:
                return ("pdf_pane_matches_open", {"index": index})
            if matches.follows(view, (args or {}).get("event")):
                # A frozen tab's double-click is Sublime's word selection
                # (T24), but for a tab frozen when its PDF closed that still
                # holds its rows (it reopens the PDF, v3.16 A) and on an
                # underlined page label (its follow says why it cannot).
                return ("pdf_pane_matches_follow", {})
        return None

    def _refuse_save(self, view, command_name, replacement):
        """Never let a save reach a PdfPane tab. Both hooks, because
        Sublime dispatches a built-in through whichever suits the caller and
        this one has to hold on every route.

        Gated on the SETTING, through _pdf_of, and not on `V.for_view` --
        which is what it asked before 2026-08-26. `VIEWERS` is a dict in
        viewer.py, and a plugin reload empties it: a Package Control
        upgrade, or Sublime restarting, leaves every PdfPane tab with its
        `pdf_pane_path`, its file name and its phantoms, and no Viewer,
        until `rebuild_views()` runs at plugin_loaded -- which waits on
        renderer discovery, and that is seconds. For those seconds the tab
        looked like an ordinary file to this refusal, and a save went
        straight through to the rescue net. That is exactly the window in
        which a "save all" is most likely: Sublime has just restored a
        session.

        The net has keyed off the setting since the day it was written, for
        this reason, spelled out in _pdf_of's docstring. This did not, and
        the two disagreed about what a PdfPane tab is.
        """
        if view is None or command_name not in _SAVE_COMMANDS:
            return None
        # From a clone, the tab's (T-wrong-6): a save with nothing to write
        # is refused with the tab's "nothing to save", not diverted and read
        # back; with marks it goes through, master's measured clone save.
        view = V.tab_of(view)
        if self._pdf_of(view) is None:
            return None
        # A plain save, UNLESS there is something to save. Since phase 3 a
        # tab can hold annotations the reader has made and not yet
        # committed, and a save is how they are committed -- so this
        # refusal has to stand aside and let the real save run, because
        # on_pre_save is where the write happens and a refused command
        # never starts one.
        #
        # Sublime's own write still does not reach the PDF: on_pre_save
        # diverts it to a throwaway file, which is the machinery the save
        # guard was built out of.
        # Or a tab dirty with nothing to write (the better undo, 4.4): its
        # save moves the save point. The same predicate as
        # PdfPaneRefuseSaveCommand's, so that command's `save` is never
        # refused back into itself (pinned in test_wiring).
        viewer = V.viewer_of(view)
        if viewer is not None and (viewer.pending or V.wants_dot(view)):
            print("PdfPane: %s is allowed through -- %d annotation(s) to "
                  "write" % (command_name, len(viewer.pending)))
            return None
        print("PdfPane: %s was refused on this tab -- it is a view of the "
              "PDF, not its text" % command_name)
        return (replacement, {})

    def _undo_instead(self, view, command_name):
        """Undo and redo mean the reader's marks inside a PdfPane tab, and in
        a clone of one whose Viewer is loaded: one history (design 2.6, G-c)."""
        if view is None:
            return None
        if self._pdf_of(view) is None and (
                view.settings().get("pdf_pane_path")
                or V.viewer_of(view) is None):
            return None
        if command_name in _UNDO_COMMANDS:
            return ("pdf_pane_undo_mark", {})
        if command_name in _REDO_COMMANDS:
            return ("pdf_pane_redo_mark", {})
        return None

    def _find_passing(self, window, command_name, args, view=None):
        """The find panel's commands, watched and never touched.

        show_panel and hide_panel for find, find_next, find_prev and
        find_all, the toggles, and a caret move -- move, move_to: findui
        reads what each means for the landing that follows
        (findui.command_passing). Nothing is replaced -- this returns None
        always, so the command runs exactly as it would have, and it has
        to: under B' their landings are how PdfPane hears them.

        `view` goes with it because a caret move is told apart by whose
        caret moved, and on_text_command hands over the find WIDGET for a
        press in the panel. on_window_command has no view of its own, so
        it passes the window's active one.
        """
        findui.command_passing(window, command_name, args, view)
        message = findui.note_toggle(window, command_name)
        if message:
            sublime.status_message(message)
        return None

    def _seen(self, window, where, command_name):
        """Every command dispatched while a find panel is up over our tab.

        Which command `enter` actually runs is the question the last two
        rounds turned on, and nothing outside Sublime can answer it. The
        gate keeps this to the seconds when it matters.

        FOUR hooks report here, not two. The recorded conclusion about
        Sublime's find panel -- that its BUTTONS dispatch no command, so no
        package can answer them -- rests on one observer: nothing appeared
        under `sublime.log_commands` when they were clicked. That inference
        assumes the console log and a listener see the same thing, and on
        2026-08-26 they were measured NOT to: File > Save printed
        `command: save {"async": true}` in the log and never reached
        on_text_command at all. Two observers that disagree in one direction
        are worth checking in the other, and the post_* hooks were never
        asked. Cheap: a list append, only while a find panel is up over a
        PdfPane tab.
        """
        if window is None or not findui.watching(window):
            return
        # Two rings, deliberately. Everything goes in for the enter
        # question; only what arrives WHILE THE PANEL ITSELF HAS FOCUS
        # counts as evidence about the buttons, because a button press does
        # not move the focus and everything else does. Without that gate the
        # first run reported YES -- and the evidence was the command
        # palette's own typing, from opening the diagnostics report.
        findui.trace("%s%s saw %s"
                     % ("while the panel had focus: "
                        if findui.panel_focused(window) else "",
                        where, command_name))

    def _seen_effect(self, view, what, modified=False):
        """Something CHANGED while a find panel is up -- not a command.

        The question never asked about the buttons was not "what did this
        dispatch" but "what changed when it was pressed". A press that never
        becomes a command can still move a selection or modify a buffer, and
        either of those is a signal a package can act on.
        """
        if view is None:
            return
        window = view.window() or sublime.active_window()
        if window is None or not findui.watching(window):
            return
        # Only in the find widget or the PDF tab. The palette, Go to Line
        # and every other panel are somebody else's business, and counting
        # them is what produced the false YES.
        if V.is_hidden_panel(view) or not (
                findui.is_find_widget(view)
                or view.settings().get("pdf_pane_view")
                or view.settings().get("pdf_pane")):
            return
        # Nor our own doing in the tab: its buffer changes only by our
        # splices of the hidden line, and the selection we set there is
        # recorded. Counted, they made the button line read YES on every
        # run (review of 2026-09-13).
        if view.settings().get("pdf_pane_view") \
                or view.settings().get("pdf_pane"):
            viewer = V.viewer_of(view)
            place = viewer.place(view) if viewer is not None else None
            if modified or place is None or viewer.is_busy \
                    or [(r.a, r.b) for r in view.sel()] \
                    == place.selected_by_us:
                return
        findui.trace("%s%s: %s%s"
                     % ("while the panel had focus: "
                        if findui.panel_focused(window) else "",
                        what, _describe(view),
                        "" if not view.sel() else " sel=%r" % (view.sel()[0],)))

    @staticmethod
    def _find_applies(view):
        """Is `view` -- the one the command was run in, or the window's
        active view -- somewhere a find command of ours applies: a
        find-family input, a PdfPane tab, or unknown? Not another widget,
        the console's input or a quick panel: its alt+f3, ctrl+d or ctrl+h
        is its own, although a PDF stays the find panel's target behind it
        (review of step 6, round 4).

        The FAMILY predicate, not the query field's: this asks where a key
        was pressed, and Replace and Replace All are pressed in the replace
        panel's own inputs, which spell themselves replace:input:find and
        replace:input:replace. Asking findui.is_find_widget here left them
        unrefused -- only the tab being read-only stopped them, and
        silently (2026-09-23). Reading a query stays with the narrow one.
        """
        return view is None or findui.is_find_family_widget(view) \
            or V.viewer_of(view) is not None

    def _find_instead(self, window, view, command_name, unsupported, first):
        """What Sublime's find panel starts over a PdfPane tab that PdfPane
        cannot honour, a sentence saying so; and Find All Under, which
        searches from the first page (`first`).

        Both hooks, like the others, because a keypress and a button press
        do not necessarily arrive the same way -- and here the view Sublime
        hands to on_text_command is the find WIDGET, not the tab, so the
        tab is looked up through the window either way.
        """
        if window is None or (command_name not in _FIND_UNSUPPORTED
                              and command_name != "find_all_under"):
            return None
        if not self._find_applies(view):
            findui.trace("%s: in another widget, left alone" % command_name)
            return None
        if findui.viewer_of(window) is None:
            findui.trace("%s: not over a PdfPane tab, left alone"
                         % command_name)
            return None                     # not our tab; leave it alone
        if command_name == "find_all_under":
            # THE ONE ACTION AMONG THESE, and an action needs a query the
            # reader can see. It searches the FIND PANEL'S query (his
            # decision (b), 2026-09-13), so from a find-family input that
            # is not the query field -- incremental find's, the replace
            # panel's two, find in files' three -- it would search
            # something other than the text under the cursor: alt+f3 in
            # incremental find's field searching the find panel's `lorem`
            # while the reader is looking at `zz`, which is bug 5 of
            # 2026-09-23 through the other door. Left to Sublime there.
            # The refusals stay wide: refusing a key changes nothing but
            # what the reader is told.
            if view is not None and findui.is_find_family_widget(view) \
                    and not findui.is_find_widget(view):
                findui.trace("find_all_under: in a find-family input that "
                             "is not the query field, left alone")
                return None
            findui.trace("%s: answered with a replacement" % command_name)
            return (first, {})
        findui.trace("%s: answered with a replacement" % command_name)
        return (unsupported, {"what": _FIND_UNSUPPORTED[command_name]})

    def _replace_instead(self, window, view, command_name, args):
        """The replace panel -- ctrl+h -- over a PdfPane tab: the find panel,
        and NOTHING_TO_REPLACE. A window command, so only this hook.

        Answered from incremental find's field too, since the refusal
        family took it in (2026-09-23): ctrl+h there would swap incremental
        find for the replace panel over a tab that cannot replace anything,
        and answering with the find panel is what it means everywhere else
        over a PDF tab. It is a swap either way; this one leaves the reader
        with a panel PdfPane can drive.
        """
        if window is None or command_name != "show_panel" \
                or (args or {}).get("panel") != "replace" \
                or not self._find_applies(view) \
                or findui.viewer_of(window) is None:
            return None
        return ("pdf_pane_no_replace", {})

    def _buffer_instead(self, view, command_name):
        """The fold commands, and copy and cut, in a PdfPane tab and its
        clones (see _FOLD_COMMANDS): in a clone they folded the page lines,
        and its rows moved under from_clone (2.6c). The setting, not the
        Viewer, for the reason in _refuse_save -- pdf_pane_view, or on a tab
        no sweep has reached yet pdf_pane; and never in the find field,
        whose own text a reader may well copy."""
        if view is None or not (view.settings().get("pdf_pane_view")
                                or view.settings().get("pdf_pane")):
            return None
        if command_name in _FOLD_COMMANDS:
            return ("pdf_pane_ignore", {})
        if command_name in _COPY_COMMANDS:
            return ("pdf_pane_ignore", {"message": NOTHING_SELECTED})
        return None

    def _zoom_instead(self, view, command_name, replacement):
        """Replace a font-size command with a page zoom, inside our tabs only.

        Returning None leaves the command alone, which is what happens
        everywhere else -- font sizing in ordinary buffers is untouched.
        Both hooks are implemented because Sublime dispatches these through
        whichever suits the caller, and a keypress and a ctrl+scroll do not
        necessarily arrive the same way.
        """
        if view is None or command_name not in _FONT_COMMANDS:
            return None
        # In a clone the tab's Viewer zooms (G-d): one zoom for the buffer,
        # drawn in both, and his text files left alone -- Sublime's own
        # font-size change writes Preferences, every view's (attack v4, F5).
        if V.viewer_of(view) is None:
            return None
        return (replacement, _FONT_COMMANDS[command_name])

    def on_modified(self, view):
        """Sublime's find panel changed, over one of our tabs.

        Only that one: the prompt is a show_input_panel widget and reports
        its own changes through the on_change callback it was given. And a
        Report tab's first edit (_report_typed_in).
        """
        self._seen_effect(view, "buffer modified in", modified=True)
        if findui.is_find_widget(view):
            findui.typed(view)
        _report_typed_in(view)

    def on_clone(self, view):
        """A Split View clone of a PdfPane tab saves in place too (Y). A
        clone of a results tab is dressed as one, if its on_activated has
        not done it first (find-all 4.5.5, RT4)."""
        V.y_everywhere(view)
        matches.view_seen(view)

    def on_activated(self, view):
        """Which tab a find panel would belong to, and where the panel is.

        Through the activations, not window.active_view(): on 4213 that is
        the tab in front even while a widget has the focus (measured, find
        fix R1, 2026-10-17), so it can tell neither when the focus moved
        into the find field nor when the target changed -- and the widget is
        not in window.views() either. Both halves are caught as they come
        past.

        This is also where a stale find-prompt mark dies. Sublime hands the
        same input-panel view to every show_input_panel in a window, so the
        moment Go to page takes focus is the moment to check that the mark
        on it is still ours -- before its first enter, which is the press
        that went missing. That widgets reach a listener at all is what the
        paragraph above is about: this callback is how the find panel is
        found.
        """
        # R6: an activation in the window: the side bar has the keyboard no
        # more (the take-over design 2.3 step 6).
        side_bar_keys(view.window() or sublime.active_window(), False)
        # First: a preview ends with its list's focus (hue rev4, UI A7:
        # before anything else here can raise and leave it in force).
        V.focus_left_the_list(view)
        # W1 (#6, the idle-lazy design 4.3): an asleep tab of this view's
        # buffer wakes at its activation, before anything below reads it --
        # the find panel's target, the asks a release lets go (AS-7, AS-8).
        # Not inside PdfPane's own close (2.5): the take or the give-back
        # puts the keyboard back at once.
        if not _closing_for_us:
            V.wake_buffer(view, "activated", by_him=True)
        # Y on a view of a keyed buffer that PdfPane has not met: a click
        # into another group makes one with no on_load and no on_clone, and
        # Split View's clone is activated before its on_clone (rigcheck-1017,
        # the native-open rig).
        V.y_everywhere(view)
        # I2 (15g): a survivor of a tab closed without a hook takes the
        # document over -- this comes as the close leaves it visible (R46).
        V.adopt_survivor(view)
        # M3: a view of a declined buffer is declined too -- before the
        # promotion's claim can read it.
        carry_declined(view)
        if preview_made_tab(view) is not None and not V.live(view):
            # Taken over at the promotion (R7/F4): the new tab's own
            # activation ran this hook for it; the closed view gets no more.
            # Only then: a widget is never live, and goes on.
            return
        findui.note_active(view)
        _activated(view)                # T1 (pwfocus)
        findui.recheck_vim(view)
        if findui.stale_mark(view):
            findui.trace("a find-prompt mark outlived its prompt -- erased")
            findui.unmark(view)
        # Find All's not-in-front note, once its PDF is in sight (N1); a
        # Split View clone of a results tab dressed, a results tab with no
        # list restored (find-all 4.5.4, 4.5.5).
        matches.activated(view)
        matches.view_seen(view)
        # `focus`, and a release of a pending ask (the declined-reload
        # rule, 1.5): a box of Sublime's closing, his return from another
        # program. Last, after every repair above.
        V.activated(view)
        # A .tex in front: a look for its PDF, at most every 2 s (findpdf
        # 4.5, FW4), so the menu's next opening knows what lists it.
        try:
            findpdf.activated(view)
        except Exception:
            traceback.print_exc()

    def on_post_text_command(self, view, command_name, args):
        window = (view.window() if view is not None else None) \
            or sublime.active_window()
        self._seen(window, "on_post_text_command", command_name)
        V.close_post(window, command_name)
        tab = V.tab_of(view) if view is not None else None
        if command_name == "pdf_pane_refuse_save" and tab is not None \
                and V.read_back_in_flight(tab):
            # ctrl+s's read-back, issued again: its Revert ran inside the
            # command, where a Revert reads nothing, and the bytes would wait
            # 1.50-1.64 s for Sublime's own re-read (diag312). Here it is not
            # inside it. The read-back still ends where the bytes are taken
            # out (VI), whichever read brings them. Through the tab: ctrl+s
            # in a clone saves there, and reads back in the same ~20 ms (V8).
            tab.run_command("revert")

    def on_deactivated(self, view):
        """F's second clear (pwfocus #6): the widget it names, if any, holds
        the focus no more. And the declined-reload rule's (1.5): `focus`
        lets go, and the deactivation goes into its view's FIFO, tagged by
        whether it came in one of our modals."""
        findui.note_inactive(view)
        V.deactivated(view)
        # R6: a view's deactivation with no activation after it: the side
        # bar has the keyboard (a Down after ctrl+0; tk-sb2) -- only while
        # another view is in front: every Down tk-sb2 logged has that shape
        # (the preview active as the view before deactivates). A focus loss
        # to another program keeps this view in front, and an image sheet
        # leaves none (review F1): neither gives the side bar the keys.
        try:
            if not view.settings().get("is_widget"):
                window = view.window()
                front = window.active_view() if window is not None else None
                if front is not None and front.id() != view.id():
                    side_bar_keys(window, True)
        except Exception:
            traceback.print_exc()
        # Leaving Find All's list (0.6 (a)): a preview goes on Back.
        matches.deactivated(view)

    def on_deactivated_async(self, view):
        """The declined-reload rule (1.5 b): the view's oldest deactivation
        is answered here, and the async thread's id read."""
        V.deactivated_async(view)

    def on_pre_close_window(self, window):
        """A window closing ends its close scope (F8), and its Find All
        list lets go of its Viewer."""
        V.window_closing(window)
        matches.window_closed(window)

    def on_post_window_command(self, window, command_name, args):
        self._seen(window, "on_post_window_command", command_name)
        V.close_post(window, command_name)
        project_command(window, command_name, post=True)
        if command_name == "close_selected":
            # It fired no on_close: Find All's close handling for the views
            # it closed, here (_close_selected_gone).
            for view_id, buffer_id in _close_selected_gone(window):
                try:
                    matches.view_gone(view_id, buffer_id)
                except Exception:
                    traceback.print_exc()
        if command_name in ("hide_panel", "show_panel") and window:
            # T4 (#8, RF-3b): a panel closed or changed -- the gate may be
            # open now.
            sublime.set_timeout(lambda: _front(window), 0)

    def on_selection_modified(self, view):
        """Where Sublime's find landed, if it landed on the hidden line of a
        PdfPane tab -- how the find panel's buttons are heard (findui.py)."""
        self._seen_effect(view, "selection moved in")
        findui.landed(view)
        # A row change in Find All's list previews it (4.3).
        matches.selection_modified(view)

    def on_query_context(self, view, key, operator, operand, match_all):
        """Context keys, so escape is only ours when it means something.

        `pdfpane_searching` while highlights are up, which is the only
        one left: `pdfpane_sync_armed` went with the arming machine.

        Context is how a binding says WHEN it applies, and it is the right
        place for "only while a search is up": without this, binding escape
        under setting.pdf_pane would swallow it in a PDF tab that has no
        search running.

        This used to say Sublime never consults a command's is_enabled, and
        that was wrong -- measured 2026-08-19. It does. A find-panel binding
        of ours never fired for months of this feature's life because its
        is_enabled answered False, and it started firing the moment that
        became `return True`. Sublime's own Default package is written the
        same way: history_list.py:633 and kill_ring.py:92 both gate on
        is_enabled from context-free bindings and would raise if it were
        ignored. So a command reached by a key binding has TWO gates, the
        context and is_enabled, and the second one is easy to forget.
        """
        if key == "pdfpane_matches_shown":
            # Find All's panel is up in this window: Escape in the PDF tab
            # closes it first, through Default's hide_panel (0.2, U13).
            value = matches.shown(view.window() if view is not None
                                  else None)
        elif key == "pdfpane_status_shown":
            # PdfPane: Status is up in this window: Escape in the PDF tab
            # closes it first, through Default's hide_panel, as for Find
            # All's list (design status-report rev 3.1, 1.4).
            window = view.window() if view is not None else None
            value = window is not None and \
                window.active_panel() == "output." + status.PANEL
        elif key == "pdfpane_matches_anchor":
            # A results tab's list holds an anchor: Escape puts back (4.5.3).
            value = matches.anchored(view)
        elif key == "pdfpane_searching":
            viewer = V.viewer_of(view)
            value = viewer is not None and viewer.search is not None
        else:
            return None
        if operator == sublime.OP_EQUAL:
            return value == bool(operand)
        if operator == sublime.OP_NOT_EQUAL:
            return value != bool(operand)
        return None

    def on_load(self, view):
        """A keyed view with no Viewer is loaded: a project's PdfPane tab
        arriving mid-session (attach it), or a kept tab re-read by Revert,
        Reopen with Encoding or a put-back (K0 only). Synchronous, so the
        tab is dirty again before anything can close it (P3, P13). And a
        read-back's first read -- the birth's -- which it ends. A view that is
        no PdfPane tab's goes to open_natively, inside this hook, so no frame
        shows its bytes (P8)."""
        if too_old():
            return
        if V.read_back_in_flight(view):
            # The first read of a read-only buffer is the only one that
            # raises an event (diag312): its bytes are taken out at once,
            # and write_buffer ends the read-back there. Every later read
            # raises none, and the poll's repair does the same (v3.13).
            viewer = V.for_view(view)
            if viewer is not None and viewer.layout is not None:
                viewer.ensure_buffer()
            # And on_load itself ends it (v3.14): it means Sublime has read
            # the file, whoever wrote the buffer meanwhile. The birth's
            # Viewer may write its page lines while Sublime still reads, so
            # that read's bytes never stand in the buffer to be taken out;
            # and a later read fires no on_load, so this end is only ever
            # the birth read's (P3, diag312).
            V.read_back_done(view)
            return
        V.loaded_keyed(view, take=take_over)
        if not view.settings().get("pdf_pane_path"):
            open_natively(view)
        # A results tab a project switch brought back (find-all 4.5.4).
        matches.loaded(view)

    # A window's PDF tabs follow its project (box 25): V.SCHEME_ROUTES names
    # these three, and each hands one pass to the UI thread, where the
    # scheme code runs.
    def on_load_project_async(self, window):
        # A project opened into this window, or its file saved from a
        # buffer (measured, 4213): its PDF tabs follow it in this pass.
        sublime.set_timeout(lambda: V.project_changed(window), 0)

    def on_post_save_project_async(self, window):
        # set_project_data in a window with a project file (4213). Without a
        # file no event fires; the next activation picks it up (S2).
        sublime.set_timeout(lambda: V.project_changed(window), 0)

    def on_post_move(self, view):
        # A PDF tab moved to another window. The synchronous move event
        # (4213, sublime_plugin.py:918): the async one waits behind every
        # plugin's async work. A move is not measurable on the rig (M8).
        # Any view of a keyed buffer (T-wrong-2): a clone moved to another
        # window follows that window's scheme.
        if V.viewer_of(view):
            sublime.set_timeout(lambda: V.project_changed(view.window()), 0)

    def on_activated_async(self, view):
        # A clone's activation is its tab's (T-wrong-3, 4): it repairs,
        # restyles (an OS switch reaches it), and Q-ACT heals its kept tab.
        V.note_async_thread()
        viewer = V.viewer_of(view)
        if viewer:
            V.ensure_ticking()
            # Cheap invariant, at the moment the reader looks at the tab: if
            # anything replaced one-line-per-page with the document's own
            # bytes, the tab repairs itself instead of staying broken until
            # it is closed. Two API calls when nothing is wrong. Handed to
            # the UI thread, because it writes to the view, and queued
            # ahead of the restyle below, so the repair comes first.
            sublime.set_timeout(viewer.ensure_buffer, 0)
            # The same shape, for colour. The Preferences hook catches a
            # scheme changed through the settings file and the project hooks
            # a project opened or saved, but not one that arrives another
            # way -- an OS light/dark switch driving `auto`, a project
            # changed with no project file, or one edited outside Sublime.
            # Handed to the UI thread, where the colour scheme's half has to
            # run (viewer.sync_scheme talks to Sublime). When nothing moved,
            # which is every activation but the rare one: one project_data()
            # read, one style() read of the window's hidden panel (three for
            # "auto"), a compare of the tab's scheme settings and a string
            # compare; no file is opened.
            sublime.set_timeout(viewer.restyle, 0)
        else:
            # Q-ACT: a kept tab heals when he looks at it -- the moment
            # Sublime itself checks a tab's file. The test reads the file,
            # so it runs here, off the UI thread; the reopen is handed back.
            V.retry_on_activation(V.tab_of(view))

    # No belt ((C), C-8): the pre checks each of its retargets instead, so
    # Sublime's write never has the PDF as its destination. A save's
    # destination, its hold and its Save As copy are its buffer's record of
    # open saves (_Gap, V.SAVES), finished once at the buffer's last
    # on_post_save (G', v3.14).
    # Where a refused save is pointed when the PDF cannot be held (the
    # T-child): under the package's own path, a zip once installed and a
    # folder two levels short unpacked. Both refuse the write and create
    # nothing (measured, RC-B). Never the document's folder. The package's
    # root, not core/ where this file lives (SUB+ D-6'): the shapes RC-B
    # measured are the root's.
    REFUSAL = savenet.refusal_path(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    def _pdf_of(self, view):
        """The PDF this tab shows, from the SETTING rather than the Viewer.

        `pdf_pane_path` is written by prepare_view and restored with the
        session; the Viewer is a runtime object that does not exist yet
        during startup or a Package Control upgrade, which is exactly when
        Sublime is restoring tabs and a "save all" can land. Keying the net
        off the Viewer left that window uncovered -- and it is the window
        where the tab looks like an ordinary file to everything else.
        """
        path = view.settings().get("pdf_pane_path")
        name = view.file_name()
        if not path or not name:
            return None
        # Not ==. retarget() is given an abspath and file_name() gives back
        # whatever Sublime made of it, and on Windows those differ by case
        # and by separator often enough that a plain comparison silently
        # turns the net off -- which is the one failure mode this net must
        # not have. Nor normcase, which took a different Thesis.pdf in a
        # case-sensitive folder for thesis.pdf (F2), and on POSIX folds
        # nothing (N1): the own-name rule, savenet.names_the_pdf, asked
        # through V.own_name, which adopts a confirmed spelling once.
        return V.own_name(view, name, path)

    def on_pre_save(self, view):
        """Every save of a PdfPane buffer passes here, once per view of the
        buffer, every pre before the write (section 3; R1, R3).

        G' (v3.14): the buffer's open saves are one record (_Gap). Every pre
        counts into it, and the FIRST pre does the work, as the KEYED view
        -- the one carrying pdf_pane_path (_keyed_for): a clone carries no
        key (R28), so its pre, coming first, does the work for a live keyed
        view of its buffer, whose own pre then only protects -- whichever
        order Sublime runs them in, and if the keyed view's never comes (the
        attack on 15g, F7). With no keyed view live -- its tab closed
        without a hook (15g) -- the clone is adopted on the spot and does
        the work as itself (C-60). A keyed pre while the work is open only
        protects (_protect): a twin's, or a save inside the gap; an unkeyed
        one then only counts. The work itself (_pre_save) fails closed: a
        raise anywhere in it ends in a refusal, never a completed save (G4,
        _fail_closed).

        A stuck buffer's save is asked about FIRST, before _open, and takes
        another road (S-5, _stuck_save)."""
        if self._stuck_save(view):
            return
        gap = self._open(view)
        keyed = None if gap is None else self._keyed_for(view, gap)
        if keyed is None:
            return
        if gap.keyed is not None:
            return self._protect(keyed, gap)
        gap.keyed = keyed.id()
        self._note_left_target(keyed, gap)
        try:
            self._pre_save(keyed, gap)
        except Exception:
            traceback.print_exc()
            self._fail_closed(keyed, gap)
        self._capture(keyed, gap)

    @staticmethod
    def _note_left_target(view, gap):
        """Option S (batch 3 (c)): the last Save As's save line about its
        target, read before this save's flush clears it with the marks; the
        finish's carry says it (_save_as_carry). Its own try."""
        try:
            reason, at = V.save_reason(view)
            # C-9's line keeps its unrecognised name `at` it: not a Save
            # As target's (the review of 2fcb643, F7).
            if at and reason not in ("copy kept", "unrecognised"):
                gap.left_target = (reason, at)
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _capture(view, gap):
        """D-1 (batch 1 item 1): one site after the keyed pre's work, every
        return path of it included -- refusals and _fail_closed too. For a
        record that names the document: the buffer's text now, which is
        what Sublime writes (the host line already cleared, or not, as the
        pre left it); whether it is loaded as Hexadecimal; and the
        document's file_state, read AFTER the flush. The document is ours
        (`save_as[1]`) for a Save As, `pdf` otherwise -- a refused Save As
        (save_as None) included. Its own try: a raise here leaves the
        record as the pre made it, and the post then checks nothing.

        The state only while the buffer is PAGE LINES (review1 F1): its
        Viewer has a layout and the buffer is what its write_buffer last
        wrote (buffer_was_written: the page count, and the host line while
        one is laid). A read-back's bytes standing in it -- the PDF's own,
        which only_page_lines' ink tolerance passes whole -- or a tab with
        no loaded Viewer make no claim (X-API-READBACK): `before` stays
        None. Not read_back_in_flight: after an overwrite a read-back over
        page text never ends (RS-C4) while the buffer is page lines."""
        if not gap.is_document:
            return
        try:
            gap.text = view.substr(sublime.Region(0, view.size()))
            gap.hexed = _hexadecimal(view)
            viewer = V.for_view(view)
            if viewer is not None and viewer.layout is not None \
                    and viewer.buffer_was_written():
                gap.before = V.file_state(
                    PdfPaneListener._document_of(gap))
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _document_of(gap):
        """The document a record's save is for: ours for a Save As
        (`save_as[1]`), `pdf` for every other record."""
        return gap.save_as[1] if gap.save_as is not None else gap.pdf

    def _stuck_save(self, view):
        """S-5 (A'''): a save of a stuck buffer -- one whose save began under
        a generation that is gone (V.stuck). Refused at REFUSAL, where
        Sublime's write fails and creates nothing (RC-B); its record, of kind
        "stuck", writes NO mark, so the dead generation's stays and the
        buffer is stuck at every later save; and its last post puts back the
        resting name that mark holds (_put_back_stuck). True if it took the
        save. A raise in the test leaves the save to _open, which refuses a
        PDF's on a fault of its own."""
        try:
            if not V.stuck(view):
                return False
        except Exception:
            traceback.print_exc()
            return False
        gap = V.SAVES.get(view.buffer_id())
        if gap is None:
            gap = V.SAVES[view.buffer_id()] = _Gap()
            gap.kind, gap.keyed = "stuck", view.id()
            try:
                view.retarget(self.REFUSAL)
            except Exception:
                traceback.print_exc()
        elif gap.kind != "stuck":
            return False
        gap.entries += 1
        # K-CAP: no caption, only S-6's line (a caption on this named tab
        # inside its pre lost Sublime's file state: U, then C, sitting 2).
        try:
            V.say_stuck(view)
        except Exception:
            traceback.print_exc()
        return True

    def _put_back_stuck(self, view):
        """S-5 (A'''), a stuck save's last post: the tab back at its resting
        name -- the one its dead generation's ledger gave (V.resting_name),
        never where this save put it, nor a name read from the world now. A
        held PDF only while a hold still holds it: holds() asked of exactly
        the recorded string, a belt that can only refuse more. A plain
        retarget, never name_tab: the mark and the line stay, for the tab is
        still stuck. Then K0. An old post that ends the
        record early is safe: Sublime's write in flight still fails at
        REFUSAL (BX-8)."""
        self._stuck_post(view)
        try:
            V.say_stuck(view)
        except Exception:
            traceback.print_exc()

    def _stuck_post(self, view):
        """A post of a stuck buffer: its stuck record's last, or one whose
        record died with its generation (a reload inside the stuck tab's own
        refused save, review F2 (b)). That save's write has ended (R1), at
        REFUSAL where its pre put it (BX-8). So the tab goes back at its
        resting name (V.resting_place: the mark's, holds() re-asked as a
        belt), by a plain retarget, unless it is named there already; then
        K0 (attack rest F3 (b)): a clean tab with unwritten marks reads
        dirty, so a close asks."""
        try:
            if not V.stuck(view):
                return
        except Exception:
            traceback.print_exc()
            return
        try:
            name = V.resting_place(view)
            if view.file_name() != name:
                view.retarget(name)
        except Exception:
            traceback.print_exc()
        try:
            for other in V.buffer_views(view):
                V.keep_dirty(other)
        except Exception:
            traceback.print_exc()

    def _open(self, view):
        """Count this pre into its buffer's record of open saves, making it
        at the first: None for a buffer that is not PdfPane's by any of I1's
        routes (V.pdfpane_buffer: a live keyed view, an orphan Viewer, page
        lines over a PDF), and None too once a fault there has refused it.
        A raise in the recognition refuses a save named after a PDF, and
        lets any other go on: a fault here never breaks a text save."""
        try:
            ours, fault = V.pdfpane_buffer(view), False
        except Exception:
            traceback.print_exc()
            ours = fault = self._names_a_pdf(view)
        if not ours:
            return None
        gap = V.SAVES.get(view.buffer_id())
        if gap is None:
            gap = V.SAVES[view.buffer_id()] = _Gap()
            # SUB+ S-1: the buffer's views say a save of it is open, in
            # Sublime's own state, so that a reload before its post leaves
            # the buffer alone (boot.py) and the next generation knows it.
            # Its own try: a raise here neither stops the save's work nor
            # lets it through.
            try:
                V.mark_save_open(view)
            except Exception:
                traceback.print_exc()
        gap.entries += 1
        # The cause, read here at the pre, where the stacks still show it
        # (RJ16e: gone by the post, 1 of 747), and carried to the last post
        # (the declined-reload rule, 1.5). Each pre decides for itself; his
        # wins (V9-6). It refuses nothing: only the ask after a refused
        # save reads it.
        caused = V.save_cause(view, type(self))
        gap.ours = gap.ours and caused
        # The record's kind (Call 18): focus-lost only if every pre of his
        # came from a quiet saver -- an explicit one wins.
        saver = V.save_saver(view)
        if not caused:
            gap.lost = gap.lost and saver == "quiet"
        elif saver == "loud":
            # Sublime shows U for a loud saver's save we drop: U's
            # deactivation is ours too (Call 20) -- if it is refused,
            # which the last post knows.
            gap.owe = view.id()
        if fault:
            return self._refuse_unrecognised(view, gap)
        return gap

    def _keyed_for(self, view, gap):
        """The keyed view this pre acts as, or None when it only counts. A
        keyed view acts as itself (C-36). An unkeyed one only counts while
        the work is open; else it acts for a live keyed view of its buffer
        (F7), or, with none, is adopted here -- with the orphan's marks --
        and acts as itself (C-60): the divert, or a refusal "not open" over
        marks it has no Viewer for yet; its Viewer comes at the post
        (_attach_adopted). A raise in the adoption refuses a save named
        after a PDF, and lets any other go on."""
        if view.settings().get("pdf_pane_path"):
            return view
        if gap.keyed is not None:
            return None
        try:
            keyed = V.live_keyed(view)
            if keyed is not None:
                return keyed
            adopted = V.adopt(view, attach_now=False)
            if adopted is None:
                return None
            gap.adopted = (view.id(),) + adopted
            return view
        except Exception:
            traceback.print_exc()
            if self._names_a_pdf(view):
                self._refuse_unrecognised(view, gap)
            return None

    @staticmethod
    def _names_a_pdf(view):
        """Is the file this view saves to a PDF (savenet.is_pdf_file)?"""
        try:
            return savenet.is_pdf_file(view.file_name())
        except Exception:
            traceback.print_exc()
            return False

    def _refuse_unrecognised(self, view, gap):
        """A raise in I1's recognition or adoption, for a save named after a
        PDF: refused at the T-child, G4's second end, which needs nothing
        made and nothing held; the post puts the name back. None."""
        gap.kind = "refused"
        if gap.keyed is None:
            gap.keyed = view.id()
        if gap.pdf is None:
            gap.pdf = view.file_name()
        try:
            view.retarget(self.REFUSAL)
        except Exception as e:              # an API that grew a guard
            print("PdfPane: could not refuse the save (%s)" % e)
        if view.settings().get("pdf_pane_path"):
            # A keyed tab (ctrl+s can start this): the line lasts, as G4's.
            self._lasting(view, "fail closed", gap.pdf or "")
        return None

    def _pre_save(self, view, gap):
        """The work of a save, the keyed view's, recorded in `gap`."""
        # EVERY SAVE FIRST TAKES THE FIND PANEL'S HOST LINE AWAY (C1, round
        # 3): plain save, refusal and Save As alike, so that Sublime writes
        # page lines alone -- a Save As's outcome is judged by them, and on
        # a Hexadecimal-loaded tab a host line with a non-hex character
        # raised "Not all characters are representable" on every save
        # (R37). Nothing lays it again until X ends (findui's _lay), and
        # its end relays it (V.relay_host). After a completed save the
        # read-back's write_buffer dropped it anyway.
        viewer = V.for_view(view)
        if viewer is not None and viewer.layout is not None \
                and viewer.suffix_region() is not None:
            viewer.clear_suffix(relay=True)
        path = self._pdf_of(view)
        if path is None:
            ours, name = view.settings().get("pdf_pane_path"), view.file_name()
            if ours and name and V.follow_rename(view, name):
                # Renamed under the tab -- the palette's File: Rename File,
                # the side bar's Rename -- and Sublime retargeted the tab.
                # It is the document under its new name, so this is a plain
                # save of it, not a Save As onto it: the Save As path below
                # copied from a path that was gone and left the page lines
                # in the renamed PDF (measured live, 138 bytes, 3 of 3).
                path = name
            elif ours and self._is_save_as(view, ours):
                return self._save_as_copy(view, ours, gap)
            else:
                if ours:
                    # C-9: a save reaching a PdfPane tab under a name the
                    # net does not recognise fails closed, at the T-child.
                    # The finish puts the tab back at the name it had.
                    gap.pdf = name = view.file_name()
                    confirmed = self._refuse(view, ours, "other", gap,
                                             own=False, line=False)
                    if confirmed:
                        # Its line lasts (a quiet ctrl+s shows no box): the
                        # name, kept `at` it; the console the whole path.
                        print("PdfPane: the save's name was %s" % name)
                        self._lasting(view, "unrecognised", name, at=name)
                return
        gap.pdf = path
        gap.is_document = True
        # THE DIVERT FIRST, and for every save that reaches a PdfPane tab.
        # The flush below changes the PDF on disk, and Sublime WATCHES the
        # file a view is pointed at: doing that while this tab still named
        # the document made the watcher reload it about a second later, and
        # the command dispatched in the meantime was swallowed. Measured in
        # the editor 2026-08-29 --
        #
        #     command: prompt_save_as
        #     reloading /C/Users/.../212111111.pdf
        #     unable to auto detect encoding ... using fallback encoding
        #
        # -- a Save As pressed inside that second did nothing at all, and
        # the same press three seconds later worked. It is the WATCHER and
        # not the retarget: the load a retarget starts does not report as a
        # reload and on_reload never fires for it, measured 2026-08-26, and
        # this one logs "reloading" and clobbers the buffer.
        #
        # And unconditionally, which it was not: the divert used to sit
        # behind the old snapshot's size limit, so a 283 MB PDF became 6
        # bytes and a deleted one got a 138-byte file in its place.
        # Measured live, 3 of 3.
        #
        # Nothing else moves: the flush writes to viewer.path, which is the
        # document either way.
        # A divert that cannot be made refuses the save: a write over the
        # PDF is never the fallback.
        if not self._divert(view, path, gap):
            return self._refuse(view, path, "noroom", gap)
        if not savenet.names_a_decoy(view.file_name() or ""):
            # C-8: the divert did not take -- the tab names no decoy, so
            # Sublime's write would not go to the temp file. Refused before
            # the flush, under IX's hold where it holds, else the T-child.
            if self._refuse(view, path, "other", gap, line=False):
                self._lasting(view, "not moved", path)
            return
        if V.save_reason(view)[0] == "noroom":
            V.clear_save_status(view)           # there was room this time
        n = V.unwritten(view)
        if n:
            # A SAVE THAT CANNOT WRITE THE MARKS FAILS, on every route, as a
            # read-only text file's save does (his decision, 2026-10-19; v3.11):
            # Sublime shows its own "Unable to save" box naming the document,
            # the tab stays dirty, and a close, a window close, an exit or a
            # project switch waiting on it stays. The line says why. Not only
            # while a close is in flight: the window's close button, the last
            # window's and Quick Switch reach no command hook, and a save that
            # "went on" there let Sublime close over marks it never wrote
            # (rig v310rig V310-9). Save All and a build stop at it, as they
            # stop at a read-only text file.
            viewer = V.for_view(view)
            reason = _not_ready(view, path)
            if reason:
                return self._refuse(view, path, reason, gap)
            elif viewer is not None and viewer.layout is not None:
                try:
                    written = viewer.flush_pending()
                    gap.flushed = written
                    message = history.save_line(os.path.basename(path),
                                                *viewer.flushed)
                    if not any(viewer.flushed) and viewer.flush_orphans:
                        # Nothing written because its ops were orphaned:
                        # never "already holds all of this" -- the orphan
                        # line says what was not written.
                        message = ("PdfPane: wrote nothing into %s"
                                   % os.path.basename(path))
                    print(message)
                    sublime.status_message(message)
                except Exception as e:
                    # The marks are KEPT. A failed write that also threw
                    # the reader's work away would be two losses for one
                    # fault.
                    reason = self._failed_cause(viewer, path, e)
                    said = V.cannot_write_said(viewer, reason, e)
                    if said:
                        # The tab's tool cannot write them (R-TOOLSAVE):
                        # Poppler, or a mutool gone -- and what can.
                        print(said)
                    elif not getattr(e, "save_reason", None):
                        print("PdfPane: could not write the annotations into "
                              "%s (%s) -- they are still unsaved"
                              % (os.path.basename(path), e))
                    # A timed-out save's own outcome (R2-1) may have written
                    # them: the console has only its save line, printed by
                    # _refuse from the one source, savenet.status_line.
                    return self._refuse(view, path, reason, gap)
        elif V.wants_dot(view) and _not_ready(view, path) is None:
            # Nothing to write (the better undo, D2, 4.4): diverted with no
            # flush, and the save point moves at its post -- never over a
            # missing file or a loading tab (C13).
            gap.no_write = True

    @staticmethod
    def _failed_cause(viewer, path, error):
        """The cause of a write that failed: a timed-out in-place save's
        own (`save_reason`, flush_pending's judgement of what it left:
        R2-1 R-C), never "changed" -- the file may be off the claim by
        our own append; "changed" when the save's check found the file
        changed, or when a stat once more finds it is no longer the claim
        (the declined-reload rule, design 2: a writer made mutool fail,
        vF6) -- "no eof" instead when the file does not end with %%EOF,
        "unread" when it cannot be read now (EOF 3.2: neither advises a
        Reload); the error's own `save_cause` ("repaired": mutool refused
        a file it had to repair, EOF 3.1; "tool": a backend that cannot
        write marks, "tool gone": the tab's mutool no longer there,
        R-TOOLSAVE); else what the file says
        (savenet.why_unwritable), or "other"."""
        judged = getattr(error, "save_reason", None)
        if judged:
            return judged
        if isinstance(error, R.ChangedOnDisk) or (
                viewer is not None and viewer.claim is not None
                and V.file_state(path) != viewer.claim):
            ends = V.complete_on_disk(path)
            return ("no eof" if ends is False else
                    "unread" if ends is None else "changed")
        cause = getattr(error, "save_cause", None)
        if cause:
            return cause
        return savenet.why_unwritable(path) or "other"

    def _protect(self, view, gap):
        """A keyed pre while its buffer's save is open (G'): a twin's (pre,
        pre, post, post: R3, rcp-twoviews), or a save inside the gap. It
        does no work -- no flush, no divert, no copy -- so it cannot move
        the buffer off a protected name, or unprotect the PDF. Named at the
        PDF (IX's refusal), it takes a hold of its own under IX's check, so
        that its write fails there too; named at the opener's decoy or Save
        As target, nothing: that write is expected, and the finish deals
        with it."""
        path = self._pdf_of(view)
        if path is None:
            return
        handle = savenet.hold(path)
        if handle is None:
            return
        gap.holds.append(handle)
        if not savenet.holds(path):
            gap.holds.remove(handle)
            savenet.release(handle)

    def _fail_closed(self, view, gap):
        """G4 (v3.14.3): a raise in the opener's work ends in a refusal,
        never a completed save -- one left at the decoy completed over
        unwritten marks, and a close's Ja went ahead (V310-9). Named at the
        PDF under a checked hold (IX), or else at the T-child: also where a
        view of the buffer saves atomically (IX's precondition, as in
        _refuse). The hold always comes before the PDF is named, never after
        (Y1), and no hold is released here: only the buffer's last
        on_post_save does that.
        The T-child needs nothing made (RC-B) and is the last statement. A
        raise after a successful flush fails closed as well: a false U over
        written marks, which the next save clears (C-33)."""
        gap.kind = "refused"
        # The record's decoy first, in its own try (15d, A39, C-55): a
        # refusal's decoy goes at once, so no raise after the retarget can
        # leave it; the post's finally stays the second net.
        try:
            self._unlink_decoy(gap)
        except Exception as e:
            print("PdfPane: could not remove the save's temp file (%s)" % e)
        pdf = gap.pdf or view.settings().get("pdf_pane_path")
        try:
            if not V.writes_in_place(view):
                V.y_everywhere(view)        # for the next save (A9)
                raise OSError("a view of %s saves with atomic_save on" % pdf)
            if not gap.holds:
                handle = savenet.hold(pdf)
                if handle is not None:
                    gap.holds.append(handle)
            if not gap.holds or not savenet.holds(pdf):
                raise OSError("%s cannot be held" % pdf)
            view.retarget(pdf)
            gap.kind = "held"
            if self._confirm_refusal(view, gap, pdf, pdf):
                self._lasting(view, "fail closed", pdf)
            return
        except Exception as e:
            print("PdfPane: the save is refused away from the PDF (%s)" % e)
        try:
            view.retarget(self.REFUSAL)
        except Exception as e:              # an API that grew a guard
            print("PdfPane: could not refuse the save (%s)" % e)
        if self._confirm_refusal(view, gap, pdf, self.REFUSAL):
            self._lasting(view, "fail closed", pdf)

    def _took(self, view, target):
        """C-8: does the tab name what a refusal retargeted it to? REFUSAL
        by names_the_refusal, the PDF (IX) by the own-name rule. Sublime
        keeps the string passed (RS-C1, 255/255): these are the existing
        rules, as they are."""
        name = view.file_name()
        if not name:
            return False
        if target == self.REFUSAL:
            return savenet.names_the_refusal(name)
        return savenet.names_the_pdf(name, target) != "not"

    def _confirm_refusal(self, view, gap, path, target):
        """C-8 (N9): a refusal's retarget is checked before anything else
        of the pre. A retarget that did not take gets ONE re-refusal -- IX
        where PdfPane's hold holds, else the T-child -- and then the chain
        stops, with a line that blames nobody and says what to do. True if
        the tab names where the refusal sent it."""
        if self._took(view, target):
            return True
        again = path if (path and gap.holds and savenet.holds(path)) \
            else self.REFUSAL
        gap.kind = "held" if again == path else "refused"
        try:
            view.retarget(again)
        except Exception as e:              # an API that grew a guard
            print("PdfPane: could not refuse the save (%s)" % e)
        if self._took(view, again):
            return True
        name = view.file_name()
        if name and savenet.names_a_decoy(name):
            # Sublime will write to the decoy the tab still names: kept on
            # the record, so the post's finally removes it after the write.
            gap.decoy = name
        self._lasting(view, "unconfirmed", path or "")
        return False

    @staticmethod
    def _lasting(view, reason, path, at=None):
        """A refusal's line that LASTS on the bar (the save net's status
        line, set_save_status), and on the console: a quiet ctrl+s shows
        no box, which was these refusals' only lasting signal (his
        decision 2026-12-09). Never raises: it comes after the refusal took,
        and nothing here may undo it."""
        try:
            print(V.set_save_status(view, reason, os.path.basename(path),
                                    at=at))
        except Exception:
            traceback.print_exc()

    def _refuse(self, view, path, reason, gap, named=None, own=True,
                line=True):
        """Make this save fail, and say why on the tab.

        IX (v3.14): the write fails AT THE PDF ITSELF, as a read-only text
        file's does. The tab goes back on the PDF, and PdfPane holds the
        file against writes (savenet.hold) and checks that the hold holds
        (savenet.holds) before it relies on it. Sublime's write then fails
        at the buffer's own unchanged file, the one failure that leaves no
        box beyond a text file's: U, or W then U on a read-only PDF (P14).
        Failed anywhere else, the next box came from what Sublime found
        there: a path that does not exist asked "Save Deleted File?" at a
        focus-lost close and cascaded into Save As dialogs (diag312 F1), an
        existing other path gave "changed on disk" (P8, P9). The hold is
        released by the buffer's last on_post_save, which fires for a failed
        save too.

        THE T-CHILD where the PDF cannot be held: it is missing, the hold
        cannot be taken (another program's handle on it, whatever that
        handle shares: 15b, which named the PDF with no hold under a writer
        sharing reading, is declined, his decision 2026-10-30, F1-ii -- no
        save is ever named at a PDF another program can let go of), the
        hold does not check (a filesystem without share modes), not
        Windows, or `own` is False (a
        Save As's refusal, C-5). And wherever a view of the buffer saves
        atomically (V.writes_in_place, IX's precondition): the hold then
        fails Sublime's move, not its write, and a read-only PDF gets
        Sublime's temp file left beside it (P14). The tab is retargeted to
        REFUSAL, where Sublime's write cannot land, and the name goes back
        at the save's finish.
        Either way Sublime reports the save failed: the buffer stays dirty,
        and a close, a window close or an exit waiting on it stays (all
        measured on 4213, with Sublime's own box naming the document).

        `gap` is the buffer's record of this save (G'): the hold goes into it
        in the statement that takes it, and the refusal itself -- the
        retarget, confirmed (C-8) -- comes before anything else, so nothing
        after it can turn it into a completed save (G rule 6). `named` is the file the line
        names when it is not `path`: a Save As's target (v3.13). The line is
        set only over unwritten marks, or for "noroom"; a Save As whose copy
        failed with none has said so in its own message, and `line` False
        is a refusal that has said why in its own words (D-12).
        """
        target, kind = self.REFUSAL, "refused"
        if own and os.path.isfile(path):
            in_place = V.writes_in_place(view)
            if not in_place:
                # Too late for this save (R5 (ii)); the next one is IX's,
                # which bounds the T-child's chain to one Save As dialog
                # per focus-lost close (R31 (d), A9).
                V.y_everywhere(view)
            handle = savenet.hold(path) if in_place else None
            if handle is not None:
                gap.holds.append(handle)
                if savenet.holds(path):
                    target, kind = path, "held"
                else:
                    gap.holds.remove(handle)
                    savenet.release(handle)
            if kind != "held" and sublime.platform() == "windows":
                print("PdfPane: could not hold %s against writes (%s); "
                      "the save is refused away from it"
                      % (os.path.basename(path),
                         "a view of it saves with atomic_save on"
                         if not in_place else "the hold did not check"
                         if handle is not None else "no handle"))
        gap.kind, gap.reason = kind, reason
        try:
            view.retarget(target)
        except Exception as e:               # an API that grew a guard
            print("PdfPane: could not refuse the save (%s)" % e)
        # The decoy goes once the refusal took; a tab still naming it keeps
        # it recorded, for the post's finally to remove after the write.
        confirmed = self._confirm_refusal(view, gap, path, target)
        if confirmed:
            self._unlink_decoy(gap)
        # A refusal that could not be confirmed keeps that line, the more
        # urgent truth (the save may have gone through).
        if line and confirmed and (reason == "noroom" or V.unwritten(view)):
            # The readiness causes are the PDF's, never a Save As target's:
            # the file the tab read changed (the declined-reload rule,
            # design 2), is missing, is not open or is loading (batch 2,
            # 1-b). The line names the file the cause is about.
            if reason in self.OUR_CAUSES:
                named = None
            print(V.set_save_status(view, reason,
                                    os.path.basename(named or path),
                                    at=named))
        return confirmed

    #: The refusal causes that are about our PDF whatever the save's
    #: target (batch 2, 1-b): _not_ready's, and "changed".
    OUR_CAUSES = ("changed", "missing", "not open", "loading",
                  "password now")

    def _is_save_as(self, view, ours):
        """Is this save headed somewhere other than our document?

        MEASURED, 2026-08-28, with `log_commands` on File > Save As:

            command: prompt_save_as
            PdfPane: a save is reaching this tab ... pdf_pane_path is
            '...\\misc\\Fortran_Coding_Guides.pdf' but the tab reports
            '...\\Downloads\\Fortran_Coding_Guides.pdf'

        Two things at once. `prompt_save_as` is dispatched as a command and
        still does NOT reach on_text_command or on_window_command -- the
        refusal never sees it, exactly as with `save`. And Sublime renames
        the view BEFORE on_pre_save, which is what the two differing paths
        say. That ordering was undocumented and is the whole reason a Save
        As could not be told from a Save; it can, and this is the test.

        What used to happen: nothing at all. `_pdf_of` returned None, so the
        net declined, and Sublime wrote the page-number buffer to the file
        the reader had just named -- 223 bytes of " 1 / 28" in something
        called .pdf, over whatever was there before.
        """
        name = view.file_name()
        if not name:
            return False
        # Asked only by the keyed view's first pre of a save (G'): a second
        # pre while one is open -- the name on the tab is then OURS, the
        # throwaway or the target already -- only protects, and never comes
        # here. Read as a Save As, it copied the document onto the
        # throwaway and moved the tab there (caught by write_probe).
        try:
            return savenet.names_the_pdf(name, ours) == "not"
        except (OSError, ValueError):
            return False

    def _save_as_copy(self, view, ours, gap):
        """Save As: the copy written first, then put over Sublime's write.

        Reachable at all because of one measurement: the view is renamed
        BEFORE on_pre_save, so `file_name()` differing from `pdf_pane_path`
        is the signal that this save is headed somewhere else. See
        `_is_save_as`.

        THE ORDER IS INVERTED, and that is the whole design. The copy used
        to be written here, in on_pre_save, with `_divert` retargeting the
        view so Sublime's own write would miss the chosen path. That is
        what a plain `save` needs and it works there. `prompt_save_as` has
        already committed to a destination by the time this hook runs, and
        moving the view off it makes Sublime abandon the save -- measured
        in the editor 2026-08-29:

            command: prompt_save_as
            PdfPane: wrote 11.pdf -- this tab now shows the copy, and
            1.pdf is unchanged
            error: Unable to save C:/Users/.../Desktop/11.pdf
            Error:

        An EMPTY error string, because nothing failed at the OS: the copy
        was written correctly and the reader got a modal saying it was not.
        Sublime simply cannot finish a save whose destination has moved
        under it.

        So Sublime writes the tab's buffer to the path the reader named,
        reports success, and on_post_save then puts the real copy over it.
        What the two orders cost is different and the difference is the
        point: diverting risks Sublime's write landing on the ORIGINAL, and
        this risks a file the reader has just named holding the tab's
        buffer for the length of one write. The original is never opened
        for writing either way, which is the guarantee this package exists
        for.

        THE COPY IS WRITTEN HERE all the same (v3.13), into a temp file of
        PdfPane's own, with the tab untouched: everything of a Save As that
        can fail is done before Sublime's write, and a failure refuses the
        Save As. Written after it, a failed copy left Sublime's page lines
        at the path he named (69 bytes, diag312). What on_post_save does
        is one byte copy into the file Sublime has just written.
        """
        target = view.file_name()
        gap.pdf = ours
        gap.is_document = True
        gap.saving_as = True
        viewer = V.for_view(view)
        # C-1 and C-3 ((C), his decision 2026-10-30, F1 = (i) "allow"):
        # every Save As is the landed Save As -- onto a new file, an older
        # copy, and the PDF itself under any spelling ("same", "unknown" or
        # "different"). D-12's refusal is gone: a Save As onto an existing
        # file replaces it, always, and onto the PDF the copy is the PDF as
        # read at this pre plus his marks, which is his save.
        if V.unwritten(view):
            # The plain save's readiness rule, in S3's order (14.23.3 (a)):
            # "missing", "not open" -- a kept tab, with nothing to write a
            # copy WITH -- or "loading", whose marks are only in the mirror
            # and a copy written now would lose. Refused visibly (his F2
            # decision): Sublime's box naming the target, the line, put
            # back on the document at the finish (rcp (a)). The put-back
            # raises no "changed on disk": the buffer's reload_file_on_change
            # is False (F1; measured quiet over a never-read buffer, the
            # rig's 'F1 arms' R-1 (iv)).
            reason = _not_ready(view, ours)
            if reason:
                return self._refuse(view, ours, reason, gap, named=target,
                                    own=False)
        if viewer is None or not target:
            # Nothing to write a copy WITH. Sublime's own write is all that
            # would happen, and the tab's buffer must not be it.
            self._divert(view, ours, gap)
            return
        # THE BUFFER IS PAGE LINES, or the Save As is refused (C1, every
        # Save As, marks or none): the outcome at the post is read from
        # what Sublime wrote, which is this buffer. The layout first,
        # because buffer_is_ours() answers True when it cannot tell, and it
        # cannot tell without one (check-2 F1); then a read-back whose
        # bytes may stand in it; then the shape itself. The host line was
        # cleared at the start of this pre.
        if viewer.layout is None or V.read_back_in_flight(view) \
                or not viewer.buffer_is_ours():
            sublime.status_message(
                "%s -- Save As again in a moment"
                % (declined.LOADING_FACT % os.path.basename(ours)
                   if viewer.layout is None else "PdfPane: %s is being "
                   "read back" % os.path.basename(ours)))
            return self._refuse(view, ours, "loading", gap, named=target,
                                own=False)
        # THE COPY FIRST (v3.13). Everything of a Save As that can fail --
        # the copy, the marks written into it -- is done here, BEFORE
        # Sublime writes the target, into a file of PdfPane's own. When it
        # fails, the Save As is refused like any save that cannot write the
        # marks: Sublime abandons its write (a retarget during Save As,
        # measured: the target is never created, rcp (a); the kept tab's
        # route, V312-6), its box names the target, the tab is put back on
        # the document in on_post_save, dirty, and the line says why.
        # Before, the copy came after Sublime's write, and a failed copy
        # left Sublime's page lines at the target (69 bytes, diag312).
        # A target inside a WSL distribution this tab's tool does not run
        # in: until R-SAVEAS reopens the tab with that place's tools (the
        # tool map, not built yet), the tab would stay on a tool that can
        # never write it again. Refused here, nothing written (the review's
        # F1), with what works now.
        why = V.unreachable(viewer.backend, target)
        if why:
            n = V.unwritten(view)
            said = ("PdfPane: could not save %s as %s -- %s; nothing was "
                    "written there, and %s is unchanged%s. Save As inside "
                    "WSL's %s or onto a Windows drive, then copy the file "
                    "there" % (os.path.basename(ours),
                               os.path.basename(target), why,
                               os.path.basename(ours),
                               "" if not n else "; your %s kept in this tab"
                               % ("mark is" if n == 1 else "%d marks are"
                                  % n),
                               viewer.backend.tools[
                                   viewer.backend.doc_tool].distro))
            print(said)
            sublime.status_message(said)
            return self._refuse(view, ours, "tool reach", gap, named=target,
                                own=False)
        # Whether a file was there, decided at the path Sublime's write goes
        # to: through a symlink, its destination (review F5).
        existed = os.path.exists(target)
        try:
            handle, made = tempfile.mkstemp(prefix=savenet.COPY_PREFIX,
                                            suffix=".pdf")
            os.close(handle)
        except OSError as e:
            print("PdfPane: could not make room for the Save As copy (%s)"
                  % e)
            return self._refuse(view, ours, "noroom", gap, named=target,
                                own=False)
        sizes = []
        # repaired-saveas WS-1/WS-2 (his decision 2026-12-08, "Save As
        # writes a whole new file"): where mutool refuses to add to the copy
        # of a file it had to repair, the copy is written whole beside it --
        # only for a target proven not to be the PDF (savenet.whole_gate),
        # asked by write_copy once the byte copy is the claim. ctrl+s never
        # gets one: it keeps refusing.
        whole_path = made[:-len(".pdf")] + "-whole.pdf"
        gate = {}

        def whole(copy):
            allowed, gate["why"] = savenet.whole_gate(target, ours, copy)
            return whole_path if allowed else None
        try:
            result = viewer.write_copy(made, sizes, whole=whole,
                                       named=os.path.basename(target))
        except Exception as e:
            if getattr(e, "save_cause", None) not in ("tool", "tool gone"):
                # The tab's tool's refusal (R-TOOLSAVE) is no fault to trace.
                traceback.print_exc()
            for path in (made, whole_path):
                try:
                    os.unlink(path)
                except OSError:
                    pass
            message = ("PdfPane: could not write the copy %s%s -- nothing "
                       "was written there, and %s is unchanged"
                       % (os.path.basename(target), declined.reason(e),
                          os.path.basename(ours)))
            print("PdfPane: could not write the copy %s: %s"
                  % (os.path.basename(target), e))
            print(message)
            sublime.status_message(message)
            # With marks, the save line says it and stays until they are
            # written (F2); with none, the message above is all there is.
            # A copy refused because the PDF is not the claim is "changed"
            # (the declined-reload rule, design 2) -- "no eof" or "unread"
            # when it does not end with %%EOF or cannot be read now, and
            # "repaired" when mutool refused to add to the copy of a file
            # it had to repair (EOF 3.1, 3.2): those are the PDF's own
            # causes, named at the PDF (no `named`), with no remedy (C26).
            # So are "tool" and "tool gone": a Poppler tab, or one whose
            # mutool is gone, which cannot write marks into any file
            # (R-TOOLSAVE), with what can on the console. Otherwise "copy
            # failed": PdfPane's own copy, never the target, which was not
            # touched (batch 2, item 1).
            cause = self._failed_cause(viewer, ours, e)
            said = V.cannot_write_said(viewer, cause, e)
            if said:
                print(said)
            if cause == "repaired" and gate.get("why") in ("same bytes",
                                                           "unreadable"):
                # L4: the gate could not prove the target is another file.
                print("PdfPane: could not tell whether %s is %s itself (%s), "
                      "so %s was not rewritten -- Save As to a new name "
                      "writes your marks into a new file" % (
                          os.path.basename(target), os.path.basename(ours),
                          "it holds the same bytes"
                          if gate["why"] == "same bytes"
                          else "it could not be read",
                          os.path.basename(ours)))
            if cause in ("repaired", "no eof", "unread", "tool", "tool gone"):
                return self._refuse(view, ours, cause, gap, own=False)
            if cause == "noroom":
                # WS-9: the whole write in TEMP found no room -- the target
                # untouched, nothing written.
                return self._refuse(view, ours, "noroom", gap, named=target,
                                    own=False)
            reason = "changed" if cause == "changed" else "copy failed"
            return self._refuse(view, ours, reason, gap, named=target,
                                own=False)
        gap.kind = "save as"
        saved_to = getattr(result[3], "saved_to", None)
        if saved_to:
            # WS-3: the copy is the whole file; the byte copy -- the PDF as
            # it was at this pre -- stays until the post, which judges the
            # PDF against it (holds_now, with `pre_size`).
            gap.byte_copy, made = made, saved_to
        # The buffer's text, which is what Sublime is about to write (C1),
        # is on_pre_save's capture after this (gap.text, gap.hexed): page
        # lines by the test above, n - 1 newlines since the clear; the post
        # judges the target against it (savenet.only_page_lines).
        gap.save_as = (target, ours, (made, result), existed,
                       sizes[0] if sizes else None)

    @staticmethod
    def _discard_copy(made):
        """The Save As copy write_copy finished, once it is no longer
        needed (v3.13): put over Sublime's write, or never used."""
        if made is not None:
            try:
                os.unlink(made[0])
            except OSError:
                pass

    @staticmethod
    def _discard_byte_copy(gap):
        """WS-3: the byte copy kept beside a whole copy until the post, once
        the post is done with it; WS-7's race keeps it (named)."""
        copy = getattr(gap, "byte_copy", None)
        if copy is not None and not getattr(gap, "byte_copy_kept", False):
            try:
                os.unlink(copy)
            except OSError:
                pass

    def _finish_save_as(self, view, gap):
        """Put the finished copy over the buffer Sublime just put at
        `target`, and adopt it -- when the target holds nothing but what
        Sublime's write of the buffer's text `text` could have put there
        (C2, savenet.only_page_lines, with C-5's lower bound). Otherwise
        PdfPane leaves it as it is, and the line says what is true of it.

        `made` is the copy _save_as_copy finished before Sublime's write
        (v3.13): its temp file and write_pending's counts. The copy goes
        over first (C-5: one byte copy, savenet.copy_over) and everything
        else follows it, so a failure leaves the marks still pending. The
        tab is put back on the original, because a tab named after a file
        holding the tab's buffer is a lie about both of them; a target that
        did not exist before the Save As (`existed`) is removed then.

        C-2 ((C)): one identity answer, asked here for every target before
        any unlink -- a target Sublime has just created reads "different"
        by its own stat. It drives only the lines: "<pdf> is unchanged" is
        said for "different" alone. It refuses and deletes nothing;
        `existed` (the pre's os.path.exists) still governs the unlink.

        C-4 ((C)): nothing here deletes the copy. `gap.went_over` is set in
        the statement after the byte copy, and on_post_save's finally
        deletes the copy only then; every other outcome keeps it, and its
        line names it (C-6, _save_as_says).
        """
        target, ours, made, existed = gap.save_as[:4]
        text, hexed = gap.text, gap.hexed
        answer = savenet.identity_answer(target, ours)
        unchanged = (" and %s is unchanged" % os.path.basename(ours)
                     if answer == "different" else "")
        viewer = V.for_view(view)
        name = os.path.basename(target)
        try:
            landed = gap.landed = savenet.only_page_lines(target, text,
                                                          hexed=hexed)
        except OSError as e:
            # Unreadable (round 3, landed finding 2): an existing target's
            # \\wsl.localhost\...\mnt\c spelling raises PermissionError at
            # its stat (R34). Its own verdict, never "absent" or "left as it
            # is": what is there cannot be said. Of the target -- the PDF,
            # read by its own path, can be (his rule: never inferred from
            # the other file; the rig's RS-C2 9p arm).
            if answer != "different":
                print("PdfPane: could not read %s to check the Save As (%s)"
                      % (name, e))
                line, holds = self._what_it_holds(gap, answer)
                return self._save_as_left(view, gap, line, "unreadable",
                                          kept=self._kept_for(gap, holds))
            print("PdfPane: could not read %s to check the Save As: %s"
                  % (name, e))
            return self._save_as_left(view, gap, (
                "PdfPane: could not read %s to check the Save As%s -- "
                "PdfPane did not put the copy there; %s may hold the buffer "
                "behind the tab's pages, not a PDF, and your marks are still "
                "unsaved" % (name, declined.reason(e), name)), "unreadable")
        if not landed:
            # The save line: the target's cause read from it -- missing (not
            # left, or deleted or moved), or held, read-only, denied (review3
            # C-1: what stopped Sublime's write, and stops a Save As again
            # while it holds); one that is there with nothing wrong with it,
            # empty or not, was left.
            if os.path.exists(target):
                # Q-1 (batch 4): what a file holds only from a read of it --
                # F-C (C-6, "read, never guessed"), for every answer: each
                # file read by its own path (_what_it_holds). A whole PDF
                # fails only_page_lines on its stat alone, never opened, so
                # a line that named what such a file held was said of files
                # PdfPane never read.
                line, holds = self._what_it_holds(gap, answer)
                return self._save_as_left(
                    view, gap, line, self._target_cause(gap, nothing="left"),
                    kept=self._kept_for(gap, holds))
            return self._save_as_left(view, gap, (
                "PdfPane: the Save As did not create %s -- nothing was "
                "written there, and your marks are still unsaved" % name),
                self._target_cause(gap, nothing="left"))
        whole = self._whole(gap)
        if whole and answer == "same":
            # WS-7 (F8): a target that is the PDF itself now -- a race since
            # the pre's gate. The whole copy never goes over it: both copies
            # are kept and named, and nothing is copied by PdfPane.
            gap.byte_copy_kept = True
            line, holds = self._what_it_holds(gap, answer)
            return self._save_as_left(view, gap, line, "left",
                                      kept=self._kept_for(gap, holds))
        if viewer is None and answer != "different":
            # C-5 (N4): no Viewer to book the marks, and a target that may be
            # the PDF itself: nothing could stop the mirror's marks being
            # written a second time into it. The copy is kept and named,
            # with C-7's one true line; for a proven "same" target, the
            # PDF's own path.
            gap.said = True
            return self._save_as_left(view, gap, (
                "PdfPane: a Save As of %s was interrupted; your annotated PDF "
                "is in %s. Close this tab without saving, copy that file over "
                "%s, then reopen it" % (
                    os.path.basename(ours), made[0],
                    ours if answer == "same" else target)), "left",
                # F-1: the kept copy is the only remedy, and the file it
                # goes over holds the page text Sublime wrote (landed).
                kept=(ours if answer == "same" else target, "page lines"))
        # C-5: one byte copy through W1's open (sharing reading only, never
        # creating). Any OSError writes nothing more, and the copy is kept
        # and named -- unless the target already holds the copy's bytes:
        # a copy that raised after its last byte did land (C4, C-46).
        try:
            savenet.copy_over(made[0], target)
        except OSError as e:
            if not savenet.same_bytes(made[0], target):
                return self._copy_not_over(view, gap, e, answer)
        gap.went_over = True
        if viewer is None:
            # C-5 (N4): a proven "different" target needs only the copy.
            # Nothing books the marks: the mirror keeps them, which is true,
            # since the PDF does not hold them.
            # 1c-1: nothing is said of the target, which holds the marks;
            # the pending ones are ours's, and the tab is kept.
            return self._save_as_left(view, gap, (
                "PdfPane: wrote %s with your marks%s -- this tab stays on %s, "
                "with them still unsaved" % (name, unchanged,
                                             os.path.basename(ours))),
                "not open", ours_named=True)
        # C-11 (F9): a text pass in the gap read the page lines and failed;
        # the copy is the document now. One in flight ends on its own.
        if viewer.index_state != "building":
            viewer.index_state = "absent"
        try:
            viewer.flush_pending(into=target, made=made)
        except Exception as e:
            traceback.print_exc()
            return self._booking_failed(view, viewer, gap, answer, e)
        # The copy went over Sublime's own write: Sublime's state is not the
        # copy's, and the buffer is clean -- it reads the copy back.
        V.read_back(view)
        if whole:
            self._whole_says(view, gap, viewer, answer)
        else:
            self._save_as_says(view, gap, (
                "PdfPane: wrote %s%s -- this tab now shows the copy%s"
                % (name, savenet.copy_marks(*viewer.flushed), unchanged)))
        # Sublime's write went into the buffer as well as onto the disk,
        # and the adopt step retargets -- which makes Sublime read the file
        # into the buffer too, without reporting it as a reload. Twice, as
        # in _undivert, for whichever tick that read lands on; poll() is
        # what actually catches it either way.
        self._repair(view)
        sublime.set_timeout(lambda: self._repair(view), 0)

    @staticmethod
    def _whole(gap):
        """Was this Save As's copy written whole (WS-1): the run's
        Flushed says so."""
        made = gap.save_as[2] if gap.save_as else None
        return bool(made and made[1]
                    and getattr(made[1][3], "whole", False))

    def _whole_says(self, view, gap, viewer, answer):
        """L1: a whole copy landed. The bar names the reading it was
        written from and what is true of the PDF -- "unchanged" for a
        target proven another file, "not written" otherwise (its bytes
        proved it at the pre); Q1's clause (WS-8) when the byte copy has
        objects after its first %%EOF. The console adds why, whose reading
        (the writer's: another mutool's can hold more or less, WS-5), and
        the slow write's clause (F10)."""
        target, ours, made = gap.save_as[:3]
        done = made[1][3]
        name, pdf = os.path.basename(target), os.path.basename(ours)
        line = ("PdfPane: wrote %s%s, whole from mutool's repaired reading of "
                "%s -- this tab now shows it, and %s %s" % (
                    name, savenet.copy_marks(*viewer.flushed), pdf, pdf,
                    "is unchanged" if answer == "different"
                    else "was not written"))
        if getattr(done, "later", False):
            line += ("; %s has objects after its first %%%%EOF (later updates "
                     "a repair can miss) -- check %s" % (pdf, name))
        self._save_as_says(view, gap, line)
        print("PdfPane: %s needed repair, and mutool cannot add to a repaired "
              "file, so %s was written whole from mutool's repaired reading "
              "of %s%s. A repair can miss parts of a file's later updates; %s "
              "keeps whatever it has.%s" % (
                  pdf, name, pdf,
                  " -- the Windows mutool's, which can hold more or less than "
                  "this tab showed" if getattr(done, "other_tool", False)
                  else "", pdf,
                  " It was written across WSL's file share (WSL's temp folder "
                  "was not available), which is slow."
                  if getattr(done, "slow", False) else ""))

    def _copy_not_over(self, view, gap, e, answer):
        """C-5: the byte copy over Sublime's write raised, and the target
        does not hold the copy. Back on the document, the marks still
        pending; the line says what the target holds, read from it (F6,
        C4), and C-4 keeps the copy, which the line names."""
        target, ours, made, existed = gap.save_as[:4]
        text, hexed = gap.text, gap.hexed
        name = os.path.basename(target)
        unchanged = (" and %s is unchanged" % os.path.basename(ours)
                     if answer == "different" else "")
        try:
            view.retarget(ours)
        except Exception:
            pass
        if not existed:
            # Sublime made this file a moment ago, with the tab's page
            # lines, and the copy over it failed (whole or in part): what
            # was there before the Save As is nothing, and nothing is what
            # is left (v3.13). At the path the write went to: a dangling
            # symlink's destination, never the link itself, which is his
            # (review F5).
            try:
                os.unlink(os.path.realpath(target))
            except OSError:
                pass
        try:
            left = savenet.only_page_lines(target, text, hexed=hexed)
        except OSError:
            left = None                 # Q-1 (Q6): not read, never "incomplete"
        held = ("nothing was written there" if not os.path.exists(target)
                else "%s %s -- do not rely on it" % (name,
                                                    self.HOLDS["unreadable"])
                if left is None else
                "%s is not a PDF: it holds what the Save As left "
                "there -- PdfPane could not put the copy there" % name
                if left else
                "%s holds an incomplete file -- do not rely on it" % name)
        line = holds = None
        if answer != "different" and os.path.exists(target):
            # F-B/F-C (C-6, "read, never guessed"): the target may be the
            # PDF itself -- the line says what it holds now.
            line, holds = self._what_it_holds(gap, answer)
        # Visibly (his F2 decision): the save line says it and stays until
        # the marks are written. Sublime has called the buffer saved at the
        # target. Under F1 (the buffer's reload_file_on_change False) no
        # read-back starts and K0 runs at once over that stale state, which
        # the setting keeps quiet; before F1 it read the document back and
        # K0 ran where that read's bytes were taken out (M1, v3.12; v3.13).
        # And when the document the tab goes back on now holds the page
        # lines Sublime wrote, a read of them would end no read-back
        # (read_landed: text PdfPane wrote), so K0 would never come (RS-C4):
        # no read-back there in any case, K0 now.
        if V.unwritten(view):
            kept = self._kept_for(gap, holds)
            if kept is not None:
                self._say_copy_kept(view, gap, kept)
            else:
                V.set_save_status(view, self._target_cause(gap), name,
                                  at=target)
        if holds != "page lines":
            # Only when the PDF itself, read by its own path, holds the
            # page lines (F-D): a target's page lines say nothing of it.
            V.read_back(view)
        V.keep_marked_dirty(view)
        self._repair(view)
        print("PdfPane: could not write %s: %s" % (name, e))
        if line is not None:
            return self._save_as_says(view, gap, line)
        self._save_as_says(view, gap, (
            "PdfPane: could not write %s%s -- your marks are still "
            "unsaved%s; %s" % (name, declined.reason(e), unchanged, held)))

    # What a failed or left Save As says of a file, by what it holds.
    HOLDS = {
        "page lines": "holds the tab's page lines",
        "part of the copy": "holds part of PdfPane's copy, not a whole PDF",
        "untouched": "still holds your PDF -- PdfPane did not write it",
        "a PDF": "holds a PDF that PdfPane did not write",
        "empty": "is empty",
        "something else": "holds something else",
        "unreadable": "could not be read",
    }

    @classmethod
    def _what_it_holds(cls, gap, answer):
        """F-B to F-E (his rule, 2026-10-31: a message never infers one
        file's state from the other's): the line for a Save As whose copy
        did not go over, onto a target that is not proven another file.
        The target and the PDF are each read by their own path
        (savenet.holds_now) and each named with what it holds -- once, for
        a "same" target, one file. The advice to copy the annotated PDF
        over the PDF only where the PDF itself holds what this Save As left
        (page lines, or part of the copy). Asked only on failure. Returns
        (the line, what the PDF holds)."""
        target, ours, made, existed, pre = gap.save_as
        text, hexed = gap.text, gap.hexed
        gap.said = True
        copy = made[0]

        def holds(path, against, size):
            try:
                return savenet.holds_now(path, text, against, pre_size=size,
                                         hexed=hexed)
            except OSError:
                return "unreadable"
        # WS-3 (F1): beside a whole copy the PDF is judged against the byte
        # copy -- the PDF as it was at the pre -- and the target against
        # the whole file, which no file of his begins with.
        byte_copy = getattr(gap, "byte_copy", None)
        whole = byte_copy is not None
        pdf = holds(ours, byte_copy if whole else copy, pre)
        said = "%s %s" % (os.path.basename(ours), cls.HOLDS[pdf])
        if answer != "same":
            held = holds(target, copy, None if whole else pre)
            if held == "untouched" and answer == "different":
                # Q-1: a file proven another, byte-equal to the PDF as read
                # at the pre (a copy of it), is not "your PDF".
                held = "a PDF"
            first = "%s %s" % (os.path.basename(target), cls.HOLDS[held])
            # Two spellings with one leaf saying the same: said once.
            if first != said:
                said = "%s; %s" % (first, said)
        if getattr(gap, "byte_copy_kept", False):
            # WS-7 (L7): both kept copies named.
            return ("PdfPane: %s; %s as it was is in %s; your annotated PDF "
                    "is in %s" % (said, os.path.basename(ours),
                                  byte_copy, copy)), pdf
        if pdf in ("page lines", "part of the copy"):
            return ("PdfPane: %s; your annotated PDF is in %s. Close this "
                    "tab without saving, copy that file over %s, then "
                    "reopen it" % (said, copy, ours)), pdf
        return ("PdfPane: %s; your annotated PDF from this Save As is in %s"
                % (said, copy)), pdf

    def _booking_failed(self, view, viewer, gap, answer, e):
        """C-6 (N3): the copy went over (`gap.went_over`), and the
        bookkeeping after it raised. The target holds the annotated PDF, so
        the line says so -- never "incomplete", never "still unsaved". The
        tab goes back on the document. For a target that may be the PDF
        itself ("same", "unknown"), the marks the copy holds are pending no
        more: the next save would write them into it a second time."""
        target, ours, made = gap.save_as[:3]
        if answer != "different":
            wrote = made[1][4]
            viewer.pending = [m for m in viewer.pending
                              if not any(m is k for k in wrote)]
            try:
                viewer._save_pending()      # the mirror, as flush_pending
            except Exception:
                traceback.print_exc()
        try:
            view.retarget(ours)
        except Exception:
            pass
        if V.unwritten(view):
            # 1c-1: our PDF's line, for PdfPane's own bookkeeping failed.
            V.set_save_status(view, "booking", os.path.basename(ours))
        V.read_back(view)
        V.keep_marked_dirty(view)
        self._repair(view)
        print("PdfPane: could not finish updating the tab after the Save As: "
              "%s" % e)
        self._save_as_says(view, gap, (
            "PdfPane: your annotated PDF was written to %s; PdfPane could "
            "not finish updating the tab%s" % (target, declined.reason(e))))

    @staticmethod
    def _target_cause(gap, nothing="other"):
        """Why a Save As's target does not hold the marks, read from it
        (savenet.why_unwritable; `nothing` when it says nothing: "other"
        where a copy failed to write it, "left" where PdfPane left it as it
        is) -- but a
        target that did not exist when the save began (`existed`, the pre's
        os.path.exists) and is missing now was not "deleted or moved": the
        Save As left no file there ("not left", batch 2, 1-a). Sublime never
        made it (the X-API route), or PdfPane removed what Sublime made
        after its copy failed (_copy_not_over)."""
        target, existed = gap.save_as[0], gap.save_as[3]
        cause = savenet.why_unwritable(target) or nothing
        return "not left" if cause == "missing" and not existed else cause

    @staticmethod
    def _kept_for(gap, holds):
        """F-1 (batch 3): where _what_it_holds's line is C-7's instruction
        -- ours holds the page lines or part of the copy -- the save line
        carries it: (the file the copy goes over, what it holds); else
        None."""
        if holds in ("page lines", "part of the copy"):
            return gap.save_as[1], holds
        return None

    @staticmethod
    def _say_copy_kept(view, gap, kept):
        """The "copy kept" save line (F-1): the file the kept copy must go
        over, what it holds, the copy's path."""
        named, holds = kept
        V.set_save_status(view, "copy kept", os.path.basename(named),
                          at=named, copy=gap.save_as[2][0], holds=holds)

    def _save_as_left(self, view, gap, message, reason, ours_named=False,
                      kept=None):
        """A Save As whose target PdfPane does not touch (C2), or one with
        no Viewer to adopt it (C-5): back on the document, the marks still
        pending, and `message` -- what is true of the target -- said. The
        copy is kept (C-4), and the line names it. The save line's `reason`
        is the branch's own (1c-1: one fact, one place, never re-derived
        from why_unwritable): of the target, kept `at` it -- or, with
        `ours` (the copy went over with no Viewer: "not open"), of our
        PDF, nothing said of the target, which holds the marks."""
        target, ours = gap.save_as[:2]
        try:
            view.retarget(ours)
        except Exception:
            pass
        if V.unwritten(view):
            if kept is not None:
                self._say_copy_kept(view, gap, kept)
            elif ours_named:
                V.set_save_status(view, reason, os.path.basename(ours))
            else:
                V.set_save_status(view, reason, os.path.basename(target),
                                  at=target)
        # A write of Sublime's that did land left the buffer clean and its
        # state the target's. Under F1 read_back starts nothing (the setting
        # keeps that stale state quiet) and K0 runs at once; with the setting
        # set back to true (the belt), the document is read back and K0
        # waits for it. One that failed left it dirty.
        V.read_back(view)
        V.keep_marked_dirty(view)
        self._repair(view)
        self._save_as_says(view, gap, message)

    SAVE_AS_KEY = V.SAVE_AS_KEY
    #: C-6 (N5): the copy the tab's last Save As kept, for as long as the
    #: file is there (_save_as_carry).
    SAVE_AS_KEPT = V.SAVE_AS_KEPT

    def _save_as_says(self, view, gap, line):
        """C-6 ((C)): a Save As outcome's line -- to the console, the
        status bar's message, and the tab's own key (SAVE_AS_KEY), which
        the tab's next save outcome replaces (_finish), all but its pointer
        to a kept copy (_save_as_carry). A copy that did not go over is
        kept (C-4) and named here, while the file is there; one an earlier
        Save As kept, still there, is named too."""
        copy = gap.save_as[2][0] if gap.save_as else None
        kept = bool(not gap.went_over and copy and os.path.exists(copy))
        if kept and not gap.said:
            line = "%s; your annotated PDF is kept in %s" % (line, copy)
        elif not kept:
            older = self._kept_copy(view)
            if older:
                line = ("%s; your annotated PDF from an earlier Save As is "
                        "still kept in %s" % (line, older))
        gap.said = True
        if kept:
            try:
                view.settings().set(self.SAVE_AS_KEPT, copy)
            except Exception:
                traceback.print_exc()
        print(line)
        # P-1 (batch 4): on the bar a kept copy in TEMP is %TEMP%\<leaf>;
        # the console keeps the full path.
        bar = V.bar_text(line, copy, self._kept_copy(view))
        sublime.status_message(bar)
        try:
            if view.is_valid():
                view.set_status(self.SAVE_AS_KEY, bar)
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _kept_copy(view):
        """The copy the tab's last Save As kept, if the file is still
        there; else None, and the pointer goes (V.kept_copy)."""
        return V.kept_copy(view)

    @staticmethod
    def _another_file(target, pdf):
        """S-1 (batch 3 review): is the last Save As's target proven
        another file than our PDF? Only then is "did not write it" true
        after this save wrote the PDF: a target that IS the PDF ("same": a
        hard link, an 8.3 name) now holds the marks, and one of unknown
        identity (9p) may -- for those the line says nothing of the target
        (no hedge: the save line already named it)."""
        try:
            return bool(pdf) and savenet.identity_answer(target, pdf) \
                == "different"
        except Exception:
            traceback.print_exc()
            return False

    def _save_as_carry(self, view, gap):
        """C-6 (N5), at every save's finish: the tab's last Save As line
        is replaced -- by this outcome's own, if it is a Save As -- but a
        pointer to a copy that Save As kept stays while the file is there,
        and goes only once it is gone. Option S (batch 3 (c)): when the
        last Save As left its target unwritten (its save line, read at this
        save's pre) and this plain save wrote the marks into our PDF, the
        line says both facts -- Sublime's Overwrite on a write-protected
        target retries the save of the tab PdfPane put back on the PDF."""
        try:
            kept = self._kept_copy(view)
            if gap.left_target is not None and gap.kind == "diverted" \
                    and gap.flushed and self._another_file(
                        gap.left_target[1], gap.pdf):
                reason, at = gap.left_target
                line = savenet.last_save_as_line(
                    os.path.basename(at), reason,
                    os.path.basename(gap.pdf or ""))
                if kept:
                    line += ("; your annotated PDF from it is still kept in "
                             "%s" % kept)
                view.set_status(self.SAVE_AS_KEY, V.bar_text(line, kept))
                print(line)
            elif kept:
                view.set_status(self.SAVE_AS_KEY, V.bar_text(
                    "PdfPane: your annotated PDF from the last Save As is "
                    "still kept in %s" % kept, kept))
            else:
                view.erase_status(self.SAVE_AS_KEY)
        except Exception:
            traceback.print_exc()

    def _divert(self, view, path, gap):
        """Point the tab at a temp file for the length of this save.

        MEASURED, 2026-08-26 on 4200: File > Save is `save` with
        {"async": true} and does NOT reach on_text_command -- the refusal
        never sees it, and no gate can fix that, because the refusal is a
        blacklist of command names and the menu's Save was not a dispatch
        it is shown (measured for Save on 4200; on 4213 the menu's Print
        does reach the hook, 2026-10-15). on_pre_save/on_post_save, by
        contrast, run for every route whatever started it. So the guarantee
        has to live here.

        Restoring afterwards is second best: the document really is
        overwritten first, Sublime notices its own write and reloads the
        file into the tab, and a crash in between would take the PDF with
        it. Retarget moves the destination instead, so the write lands on a
        throwaway file and the PDF is never opened for writing. The pre
        reads the name back right after (C-8): a retarget that did not take
        refuses the save before the flush.

        Recorded in the buffer's `gap`, the decoy as soon as it is made, so
        the finish removes it whatever happens next. True if diverted.
        """
        try:
            handle, temp = tempfile.mkstemp(prefix=savenet.DECOY_PREFIX,
                                            suffix=".txt")
            os.close(handle)
        except OSError as e:
            print("PdfPane: could not make a decoy for the save (%s)" % e)
            return False
        gap.decoy = temp
        try:
            view.retarget(temp)
        except Exception as e:              # an API that grew a guard
            self._unlink_decoy(gap)
            print("PdfPane: could not divert the save (%s)" % e)
            return False
        gap.kind = "diverted"
        return True

    @staticmethod
    def _unlink_decoy(gap):
        """The decoy goes: a refusal's at once, a completed save's at its
        finish. How many bytes Sublime wrote into it."""
        landed = 0
        if gap.decoy:
            try:
                landed = os.path.getsize(gap.decoy)
                os.unlink(gap.decoy)
            except OSError:
                pass
            gap.decoy = None
        return landed

    def _undivert(self, view, gap):
        """Put the document's name back, and say where the write went: the
        finish of a plain save or a refusal, at the buffer's last
        on_post_save (G'). The name is the buffer's, so any live view of it
        puts it back."""
        path, kind = gap.pdf, gap.kind
        if kind not in ("diverted", "refused") or path is None:
            # "held": IX left the tab on the PDF, and nothing was written or
            # read. Its holds end with the finish: every write that can
            # follow -- W's Overwrite included -- begins with an on_pre_save
            # of its own, which decides afresh (P14 ow-a0, R1 (d), R29).
            if kind == "held":
                self._repair(view)
            return None
        V.name_tab(view, path)
        landed = self._unlink_decoy(gap)
        quiet = False
        if kind == "refused":
            # Nothing was diverted, and the refusal has said why. Sublime's
            # failed save kept the buffer's state, the PDF's (v3.12: the
            # buffer was read back before it held a mark), so the put-back
            # meets a dirty buffer whose state matches: no box.
            quiet = True
        else:
            # A COMPLETED save: Sublime's state for the buffer is the decoy's.
            # Before F1 the clean buffer read the PDF back now (v3.12), the
            # read ending where its bytes were taken out (v3.13). Under F1 the
            # buffer's reload_file_on_change is False, so the stale state is
            # measured quiet (rig 'F1 arms (2911739)' R-1 (i), R-4) and
            # read_back starts nothing: no bytes, no repair, no freeze
            # (X-RELOAD-FREEZE's T2). It stays for a buffer set back to true.
            V.read_back(view)
        # Putting the name back makes Sublime read the file into the
        # buffer, and it does NOT report that as a reload -- on_reload never
        # fires, so the tab was left showing the PDF's own bytes with the
        # phantoms laid over them. Measured in the editor, 2026-08-26, the
        # first time this diversion ran.
        #
        # Twice here, for the case where retarget() reads the file
        # synchronously or on the next tick. The load is measured to come
        # about a SECOND later, though, and its timing is not knowable from
        # here -- so the thing that actually catches it is poll(), which
        # checks the buffer's shape eight times a second. Guessing at delays
        # is what this used to do, and it missed.
        self._repair(view)
        sublime.set_timeout(lambda: self._repair(view), 0)
        if quiet:
            return None
        if landed:
            print("PdfPane: the save was diverted -- %d bytes went to a "
                  "temp file and %s was never opened for writing"
                  % (landed, os.path.basename(path)))
        return landed

    def _repair(self, view):
        """One line per page, if something replaced the buffer."""
        if not view.is_valid():
            return
        viewer = V.for_view(view)
        if viewer is not None:
            viewer.ensure_buffer()

    def on_post_save(self, view):
        """A save of the buffer is over -- for a failed save too. At the
        buffer's LAST on_post_save no write of it can still come (every
        write precedes its own post, R1), and the save's record is finished
        there, once (G'): the record leaves the ledger, its work's ending
        runs (_finish), and every hold is released and the decoy and the
        Save As copy removed whatever that ending does (G rule 6). Then,
        with nothing of PdfPane's holding the PDF, the line reads its cause
        again (_read_cause_again)."""
        # A results tab saved is his file now: its list lets go (find-all
        # 4.5.5, C39). A results tab is never a PDF's buffer.
        matches.saved(view)
        gap = V.SAVES.get(view.buffer_id())
        if gap is None:
            # A save of a stuck buffer whose record died with its generation
            # ends here: the put-back that record's post would have made,
            # then K0.
            self._stuck_post(view)
            return
        gap.entries -= 1
        if gap.entries > 0:
            return
        del V.SAVES[view.buffer_id()]
        if gap.kind == "stuck":
            return self._put_back_stuck(view)
        keyed = self._keyed_view(view, gap)
        self._attach_adopted(keyed, gap)
        try:
            try:
                self._finish(keyed, gap)
            finally:
                for handle in gap.holds:
                    savenet.release(handle)
                gap.holds = []
                self._unlink_decoy(gap)
                if gap.save_as is not None:
                    # C-4: the one decider. A copy goes only once it went
                    # over its target; otherwise it is kept, and named --
                    # by its outcome's line, or here when a raise left none
                    # (N4: before the copy-over, so the target may hold the
                    # page lines).
                    # WS-3: the byte copy beside a whole copy goes here,
                    # whatever the outcome -- but WS-7's, kept and named.
                    self._discard_byte_copy(gap)
                    if gap.went_over:
                        self._discard_copy(gap.save_as[2])
                    elif not gap.said:
                        name = os.path.basename(gap.save_as[0])
                        self._save_as_says(keyed, gap, (
                            "PdfPane: the Save As to %s did not finish -- %s "
                            "may hold the tab's page lines, not a PDF"
                            % (name, name)))
        finally:
            # SUB+ S-1: last, when nothing of the save is held any more, and
            # whatever raised before it; its own try, so a raise here keeps
            # no hold.
            try:
                V.erase_save_mark(keyed)
            except Exception:
                traceback.print_exc()
        self._attach_skipped(gap)
        if keyed.buffer_id() in _DEFERRED:
            # R-REOPEN's deferral (N4): posted here, after erase_save_mark,
            # so gate (3) and its dialog run out of the save hook, after the
            # rest of this post.
            buffer_id = keyed.buffer_id()
            sublime.set_timeout(lambda: reopen_after_save(buffer_id), 0)
        self._read_cause_again(keyed, gap)
        self._check_overwritten(keyed, gap)
        # X's end when no read-back follows (a refusal, a Save As that did
        # not land): the decoys the pre took away are laid again (C1).
        V.relay_host(keyed)
        # `u_owed` (Call 20): owed only for a save Sublime could not make,
        # which is the one it shows U for; a save that went through leaves
        # none. It never raises.
        V.u_owed_at_post(keyed.buffer_id(), gap.owe,
                         gap.kind in ("held", "refused"))
        # The declined-reload rule (1.3): a refused save whose reason is
        # "changed" asks, after its last post -- one record, posted, never
        # a modal here; dropped when our own ask caused it (1.5).
        if gap.reason == "changed" and gap.kind in ("held", "refused"):
            try:
                V.post_refused(keyed, gap.ours, gap.saving_as,
                               gap.lost or gap.deactivated)
            except Exception:
                traceback.print_exc()

    @staticmethod
    def _attach_skipped(gap):
        """D-4''': the views rebuild_views passed by while this save was
        open get their Viewers now, after the finish -- the name put back,
        the belt run, the holds released -- as rebuild_views would have
        given them (_rebuild_one). Only the views it recorded, and of those
        only one still open, keyed and without a Viewer; the adopted one is
        _attach_adopted's. A completed save's clean views are asked to read
        back at once, now that a Viewer tracks the read (as _undivert does
        for a tab that had one at the finish) -- dormant under F1, the
        buffer's reload_file_on_change False. Nothing for a stopped generation, whose
        save hooks outlive a failed start. A stuck tab's record never gets
        here: its post returns at _put_back_stuck first (pinned)."""
        if sublime.retired:
            return
        adopted = gap.adopted[0] if gap.adopted is not None else None
        try:
            open_now = {view.id(): view for window in sublime.windows()
                        for view in window.views(include_transient=True)}
        except Exception:
            traceback.print_exc()
            return
        for view_id in gap.skipped:
            view = open_now.get(view_id)
            if view is None or view_id == adopted \
                    or not view.settings().get("pdf_pane_path") \
                    or V.for_view(view) is not None:
                continue
            try:
                V._rebuild_one(view)
                if gap.kind == "diverted" and not view.is_dirty():
                    V.read_back(view)
            except Exception:
                traceback.print_exc()

    @staticmethod
    def _attach_adopted(view, gap):
        """A view this save's pre adopted (C-60) gets its Viewer at the
        buffer's last post, before the finish: its read-back then ends in
        its own write_buffer, and its next save writes the marks."""
        if gap.adopted is None or gap.adopted[0] != view.id():
            return
        try:
            V.finish_hand_over(view, *gap.adopted[1:])
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _read_cause_again(view, gap):
        """A refusal that found the PDF read-only asks why_unwritable again,
        AFTER the save's holds are released -- read before, it found
        PdfPane's own hold and said "open in another program" (F4).
        W's Overwrite starts a new save whose pre still finds the PDF
        read-only, and Sublime clears the attribute only after it (R29,
        9/9): that retry is refused too, and writes nothing (his decision,
        D-6). So its post is where the attribute is first seen gone, and
        the line says to save again (14.23.17.1, C-35). The first save's
        post comes before W (R1 (d)), and keeps the read-only line. Any
        other cause the re-read finds gets its own line."""
        if gap.reason != "read-only" or not view.is_valid() \
                or not V.unwritten(view):
            return
        cause = savenet.why_unwritable(gap.pdf)
        if cause == "read-only":
            return
        line = V.set_save_status(view, cause or "writable now",
                                 os.path.basename(gap.pdf))
        print(line)

    @classmethod
    def _check_overwritten(cls, view, gap):
        """D-2 (batch 1 item 1, his decision 2026-11-17: warn only): at the
        record's last post, does the document hold this buffer's write? A
        later listener's on_pre_save can point the tab back at the PDF
        after PdfPane sent the save elsewhere, and Sublime then writes the
        page text over it (RIG-1: 69 B of '\n'; a Save As's original,
        RIG-4 1-F). PdfPane writes, protects and restores nothing: it says
        so (D-3). It fires when the file changed since the pre's capture
        (`gap.before`; None makes no claim), holds nothing but what the
        write of `gap.text` could put there (only_page_lines), and is not
        0 B unless the tab is Hexadecimal-loaded (a build's truncate reads
        the same). A Save As's target that took the write (`landed` True)
        is C-6's to say. Its own try: any raise is one console line, and
        the post's work after it still runs."""
        if not gap.is_document or gap.before is None:
            return
        try:
            path = cls._document_of(gap)
            if path is None or (gap.save_as is not None
                                and gap.landed is True):
                return
            # The stat itself, not file_state, which reads a stat error as
            # "missing": a sharing violation is this check's to say.
            try:
                now = V._state_of(os.stat(path))
            except FileNotFoundError:
                return
            if now == gap.before:
                return
            if not savenet.only_page_lines(path, gap.text, hexed=gap.hexed):
                return
            if now[1] == 0 and not gap.hexed:
                return
            bar, full = cls._overwritten_lines(gap, path, now[1])
            print(full)
            # A line already up stays (review1, class 3): it lives only
            # while the file is not a complete PDF, so it is still true, and
            # a later overwrite (a listener armed for every save) would say
            # it again without the first one's lost annotation changes.
            if not view.get_status(V.OVERWRITTEN):
                V.say_overwritten(view, bar)
        except Exception as e:
            print("PdfPane: could not check %s after the save (%s)"
                  % (os.path.basename(gap.pdf or ""), e))

    @staticmethod
    def _overwritten_lines(gap, path, size):
        """D-3: (the bar's short line, the console's full text) for a
        document Sublime's write of this buffer went over: what happened,
        what probably did it, what he can do. A Save As's kept copy is
        named, with C-7's instruction; "landed" None (the target could not
        be read) blames no one."""
        name = os.path.basename(path)
        if gap.save_as is not None:
            target, copy = os.path.basename(gap.save_as[0]), gap.save_as[2][0]
            if gap.landed is None:
                cause = "by this Save As or another plugin's save"
                how = (" -- by this Save As (if %s is another name for %s: "
                       "PdfPane could not read %s to tell) or by another "
                       "plugin's save" % (target, name, target))
            else:
                cause = "probably another plugin's save"
                how = (": probably another plugin's save handler (or a "
                       "script) pointed this tab back at %s" % name)
            return (
                "PdfPane: %s was overwritten with this tab's page text -- "
                "%s; %s" % (name, cause, V.KEPT_COPY_SAID),
                "PdfPane: during the Save As to %s, %s (%s) was overwritten "
                "with %d bytes of this tab's page text%s. Your annotated PDF "
                "is kept in %s. Close this tab without saving, copy that "
                "file over %s, then reopen it." % (
                    target, name, path, size, how, copy, name))
        remedy = "this save kept no copy: rebuild it or restore a backup"
        rest = (
            "probably another plugin's save handler (or a script) pointed "
            "this tab back at %s after PdfPane had sent the save elsewhere."
            "%s This save kept no copy of it, and undo in the tab cannot "
            "bring it back (the tab holds page text, never the PDF's "
            "bytes). If %s is built (LaTeX), build it again; otherwise "
            "restore it from a backup. Once it is a complete PDF again, the "
            "tab follows it as it follows any change on disk." % (
                name, " The %d annotation change(s) this save had just "
                "written into it are gone with it." % gap.flushed
                if gap.flushed else "", name))
        if size == 0:
            return (
                "PdfPane: %s is now empty -- if no build is writing it, "
                "probably another plugin's save; %s" % (name, remedy),
                "PdfPane: after this save %s (%s) is empty (0 bytes). If no "
                "build is writing it, a save PdfPane did not direct wrote "
                "this Hexadecimal tab's page text (Sublime writes it as 0 "
                "bytes) over it: %s" % (name, path, rest))
        return (
            "PdfPane: %s was overwritten with this tab's page text%s -- "
            "probably another plugin's save; %s" % (
                name, " (%d annotation changes lost)" % gap.flushed
                if gap.flushed else "", remedy),
            "PdfPane: after this save %s (%s) holds %d bytes of this tab's "
            "page text, not a PDF. A save PdfPane did not direct wrote them "
            "there: %s" % (name, path, size, rest))

    @staticmethod
    def _keyed_view(view, gap):
        """The view whose pre did the work, if it is still open; else a
        keyed view of the buffer; else `view`."""
        views = V.buffer_views(view)
        for other in views:
            if other.id() == gap.keyed and other.is_valid():
                return other
        for other in views:
            if other.is_valid() and other.settings().get("pdf_pane_path"):
                return other
        return view

    def _finish(self, view, gap):
        """The save's ending, on the keyed view, its record already out of
        the ledger so that K0 does not wait for it."""
        # A Save As of ours is waiting for exactly this: Sublime has now
        # finished writing to the path the reader named, so the copy can go
        # over it without moving the destination under a save in flight.
        # Nothing below applies: the document was never the destination.
        # C-6: the tab's last Save As line is replaced by this outcome --
        # all but its pointer to a copy still kept (N5).
        self._save_as_carry(view, gap)
        if gap.kind == "save as":
            return self._finish_save_as(view, gap)
        if gap.no_write and gap.kind == "diverted":
            # A completed save with nothing to write moves the save point
            # and clears the dot, on every route (D2, 4.3): ctrl+s, File >
            # Save, Save All, the close box's Save, exit's.
            viewer = V.for_view(view)
            if viewer is not None and viewer.layout is not None:
                viewer.history.saved()
                viewer._save_pending()
                message = history.save_line(os.path.basename(viewer.path))
                print(message)
                sublime.status_message(message)
        # A tab that could not even try its marks must not read clean over
        # them: dirty again BEFORE the put-back, whose retarget then meets
        # a dirty buffer (the refusal's measured case: no re-read).
        V.keep_dirty(view)
        # A save that left marks unwritten (a failed flush, a tab that could
        # not try) must not leave the tab clean for Sublime's next snapshot
        # (the session ~0.5 s after a save, rig r38): dirty again before the
        # put-back, whose retarget then meets a dirty buffer (RC-K7(a)).
        V.keep_marked_dirty(view)
        # The name comes back. No belt follows (C-8): a plain save's pre
        # checked that its divert or refusal took before the flush, so
        # Sublime's write never had the PDF as its destination.
        self._undivert(view, gap)

    def on_reload(self, view):
        # Sublime reloaded the PDF into a buffer that is meant to hold one
        # line per page. Put it back before anything reads a page offset.
        # His File > Revert or Reopen with Encoding, seen by the bytes
        # landing, reads the file again (the declined-reload rule, 0.4;
        # under F1 Sublime's own box never comes for a PdfPane tab): asked
        # before the rebuild takes them out.
        viewer = V.for_view(view)
        if viewer:
            landed = viewer.his_reload_landed()
            viewer.rebuild_buffer()
            if landed:
                viewer.reload()

    def on_revert(self, view):
        self.on_reload(view)

    def on_pre_close(self, view):
        # Under G' this touches no record of an open save: no release, no
        # finish, no put-back, no decoy or copy removed. On every route
        # measured the save's post came first and finished it (R1, R31 (b));
        # on one where a post were still to come, Sublime's write could
        # still follow it, and a release here would unprotect the PDF
        # (14.23.17.11).
        # The buffer's read-back goes only with its last view (C-30).
        V.read_back_closed(view)
        # A Split View clone is left holding the document: it gets the keys
        # and the marks while the Viewer can still give them, and its own
        # Viewer at the end of this hook (15f, design 14.23.17.19 H): this
        # hook fires only for a close that goes ahead, and nothing later can
        # tell a closed view from a living one in 4213 (R17). The password
        # is read before the original's Viewer closes; a kept original with
        # no Viewer hands over too (F5).
        viewer = V.for_view(view)
        password = viewer.held_password() if viewer is not None else None
        heir = V.hand_over(view)
        # The heir's own place in this Viewer, before it closes (V7).
        place = viewer.taken_place(heir) \
            if viewer is not None and heir is not None else None
        # Each step guarded: a raise here would skip the heir's attach. (4213's
        # sublime_plugin traps a listener's raise, prints it and runs the next
        # listener -- measured -- but the rest of this hook is lost.)
        if viewer:
            for step in (lambda: findui.forget_view(view), viewer.close):
                try:
                    step()
                except Exception:
                    traceback.print_exc()
        if heir is not None:
            try:
                V.finish_hand_over(heir, password, place)
            except Exception:
                traceback.print_exc()

    def on_close(self, view):
        # 4213's closed view still answers is_valid(), with its settings:
        # its id is recorded so that hand_over never names it the heir --
        # a window close or Close Other Tabs closing the clone before the
        # original (15f's F1).
        V.CLOSED.add(view.id())
        V.drop_carry(view)              # a carry never taken (C-10)
        V.view_closed(view)             # its deactivations' FIFO (V8-6)
        # Find All's lists parked for an heir that got no Viewer: told the
        # PDF closed once its buffer's last view is gone (E10); a route with
        # no on_close tells them at on_close_buffer (E10-CS).
        try:
            V.lists_parked_last_close(view)
        except Exception:
            traceback.print_exc()
        # Find All's panel moves to another view of the PDF in its window,
        # or goes with the last one (L14); a results tab's list ends with
        # its buffer's last view (T16). Close Selected Tabs, which fires no
        # on_close, runs the same at its post-command.
        try:
            matches.view_closed(view)
        except Exception:
            traceback.print_exc()

    def on_close_buffer(self, buffer):
        # The buffer's last view is gone, on every route that closes it --
        # Close Selected Tabs too, which fires no on_pre_close and no
        # on_close (closesel rig, 4215 + 4213): Find All's lists still
        # parked for its heir are told the PDF closed (E10-CS). After an
        # on_close that told them, nothing is parked: a no-op. A window close
        # fires this hook too, after every view's on_close (closecmds rig,
        # 2026-11-24, 4215 + 4213); the on_close call stays because
        # matches.view_closed (view_gone), right after it, takes the parked
        # lists as told at that on_close (E10).
        try:
            V.lists_parked_buffer_closed(buffer.id())
        except Exception:
            traceback.print_exc()

    def on_exit(self):
        at_exit()


# --------------------------------------------------------- viewer commands

class Redrawing(Exception):
    """A menu press on a page still showing the previous build's raster
    (PdfPaneBase.layout_point). Its argument is the page, 0-based."""


class PdfPaneBase(sublime_plugin.TextCommand):
    """Base for commands that only make sense in a view of a PDF: a PdfPane
    tab, or a Split View clone of one, which does what the tab does, acting
    on the view he is in (design 2.6a, his decision 2026-11-05).

    The buffer's state is read through the tab -- the keyed view of the
    buffer: the hold, its line, the Viewer, the mirror, the marks, the zoom
    -- in run, is_visible, is_enabled and description alike. The view's own
    state is its place, `viewer.place(self.view)`: where it is, its history,
    its page. A press in a clone is mapped by the clone's own rows
    (layout_point). In a clone of a tab not loaded nothing is offered
    (V.viewer_of). A diagnostic measures the tab's own Viewer and view, so
    in a clone it says where to run it instead (only_in_the_tab).

    Deliberately not named *Command: Sublime registers every class whose name
    ends in Command, and this one has no run() to offer.
    """

    def tab(self):
        return V.tab_of(self.view)

    def viewer(self):
        return V.viewer_of(self.view)

    def only_in_the_tab(self):
        """True, having said so, when this runs in a clone: a diagnostic
        measures the tab's own Viewer and view (design 2.6a)."""
        if self.tab().id() == self.view.id():
            return False
        sublime.status_message("PdfPane: run this in the PDF's own tab")
        return True

    def is_enabled(self):
        return self.viewer() is not None

    def is_visible(self):
        return self.is_enabled()

    def point_under(self, event):
        """(page, x_pt, y_pt) for a menu press, or None off the paper.

        The gate an entry needs before it offers to do something to a page.
        A menu item has no context key, so is_visible() is the only thing
        deciding whether it appears, and **an entry must never offer what
        it will refuse** -- reported from the editor 2026-08-28, where
        "Highlight this word" was shown over the grey margin beside the
        paper and everywhere else besides.
        """
        viewer = self.viewer()
        if viewer is None or event is None or viewer.layout is None:
            return None
        try:
            x, y = self.layout_point(event)
        except Exception:
            return None
        return viewer.layout.point_pt(x, y, viewer.paper_left())

    def layout_point(self, event):
        """The press, (x, y) in the Viewer's layout: read in this view and,
        in a clone, mapped by the clone's own rows (Place.window_to_layout):
        the two views' layouts differ where a page's line wraps in one.

        Raises Redrawing on a page still showing the previous build's
        raster (keep the old pages): every entry's answer there would be
        the new build's at a point the reader sees the old one at. Every
        caller takes an exception for "no usable position", so every point
        entry is hidden there, and the menu's first row says why
        (PdfPaneIndexNoteCommand). And on a page not drawn (the drawn
        window): a press in a spacer, in the tick before the poll draws its
        block, would act on a page the reader cannot see (CM-10, RW-7) --
        redrawing() answers True there too."""
        x, y = self.raw_layout_point(event)
        viewer = self.viewer()
        hit = viewer.layout.point_pt(x, y, viewer.paper_left()) \
            if viewer.layout is not None else None
        if hit is not None and viewer.redrawing(hit[0]):
            raise Redrawing(hit[0])
        return x, y

    def raw_layout_point(self, event):
        """layout_point without the previous build's gate: for the row that
        names it."""
        return self.viewer().place(self.view).window_to_layout(
            (event["x"], event["y"]))

    def said_redrawing(self, event, verb="do that", mark=False):
        """True, having said why, when a point entry's run lands on a page
        still showing the previous build's raster: a menu built over a
        drawn page whose reload landed before the click (X-RCLICK-
        RECOMPILE). First in each such run, before the helpers that read
        layout_point's Redrawing as "no position" and would say "no link
        there" or "that is not on a page" (truth F1). While the file's
        state stops reads (writing, reloading, paused), that state's own
        line, as the run's disk check says it (`verb`, `mark` as there);
        else "page N is being redrawn". A page not drawn yet (the drawn
        window: its block a spacer until the poll draws it) says that, and
        never the file's state, which is not why it waits."""
        viewer = self.viewer()
        page = self.raw_page(event)
        if page is None or not viewer.redrawing(page):
            return False
        if not viewer.drawn(page):
            sublime.status_message("PdfPane: page %d is not drawn yet -- "
                                   "try again in a moment" % (page + 1))
            return True
        if viewer.reading_state() is not None:
            viewer.disk_allows(verb, mark=mark)
            return True
        sublime.status_message("PdfPane: page %d is being redrawn -- try "
                               "again in a moment" % (page + 1))
        return True

    def raw_page(self, event):
        """The page a press is on, kept page or not, or None: for what reads
        no point of the picture (the menu's row, Copy > This page, the
        run's line)."""
        viewer = self.viewer()
        if viewer is None or event is None or viewer.layout is None:
            return None
        try:
            x, y = self.raw_layout_point(event)
        except Exception:
            return None
        hit = viewer.layout.point_pt(x, y, viewer.paper_left())
        return None if hit is None else hit[0]

    def page_read_here(self, viewer, event):
        """The page this view is reading: None in the tab (its own). In a
        clone, the page pressed -- a kept page too: Copy > This page reads
        the file, not the picture (X-KEEP-THISPAGE; truth F3) -- else the
        clone's first page on screen."""
        if self.tab().id() == self.view.id() or viewer.layout is None:
            return None
        page = self.raw_page(event)
        if page is not None:
            return page
        return viewer.place(self.view).current_page()

    def text_under(self, event):
        """Is there TEXT where the menu was opened? None if not yet known.

        The gate for every entry that acts on words. `point_under` asks the
        weaker question -- is there a page -- and for a while that was the
        only one answerable here: knowing whether a WORD was under the
        pointer meant the page's character boxes, which is a subprocess,
        and a menu opens now.

        It stopped being true when the row geometry the index builds began
        to be kept for every document rather than only for the ones inverse
        search can run on. Telling text from blank paper needs geometry and
        not words, and `Viewer.text_near` has it in memory.

        NONE while a page is still being indexed, and the callers show the
        entry then -- see `text_near`. Off the paper is False rather than
        None: there is no page, so there is certainly no text.

        NOT for every entry. A sticky note goes on bare paper on purpose,
        so `pdf_pane_note_here` asks `point_under` and is right to.
        """
        viewer = self.viewer()
        hit = self.point_under(event)
        if viewer is None or hit is None:
            return False
        return viewer.text_near(hit[0], hit[1], hit[2])

    def loaded(self):
        """The viewer, once it has geometry. Commands that need pages call
        this instead of viewer(), because a tab exists for a moment before
        its geometry lands."""
        viewer = self.viewer()
        if viewer is None or viewer.layout is None:
            V.say_not_ready(self.view)          # the tab's own line (L-1)
            return None
        return viewer


class PdfPaneZoomWindowCommand(sublime_plugin.WindowCommand):
    """Window-command face of pdf_pane_zoom.

    Only here so on_window_command has something legal to return: Sublime
    will not accept a TextCommand as the replacement for a window command.
    """

    def run(self, factor=None, absolute=None, fit=False):
        view = self.window.active_view()
        if view is not None:
            view.run_command("pdf_pane_zoom", {"factor": factor,
                                               "absolute": absolute,
                                               "fit": fit})

    def is_enabled(self):
        view = self.window.active_view()
        return view is not None and V.viewer_of(view) is not None


class PdfPaneZoomCommand(PdfPaneBase):
    """Zoom by a factor, to an absolute scale, or to a fit.

    `fit` takes "width", "page" or "height"; `true` still means width, which
    is what it has always meant and what the shipped key bindings send.
    """

    FITS = ("width", "page", "height")

    def run(self, edit, factor=None, absolute=None, fit=False):
        viewer = self.loaded()
        if not viewer:
            return
        mode = fit if isinstance(fit, str) else ("width" if fit else None)
        if absolute == "fit":
            mode = "width"
        if mode is not None:
            if mode not in self.FITS:
                return sublime.status_message(
                    "PdfPane: no such fit: %r -- \"width\", \"page\" or "
                    "\"height\"" % (mode,))
            viewer.set_zoom(self._fit(viewer, mode))
        elif absolute is not None:
            viewer.set_zoom(float(absolute))
        elif factor:
            viewer.set_zoom(viewer.zoom * float(factor))

    def _fit(self, viewer, mode):
        """The zoom that fits the current page the way `mode` asks.

        Fit-width is 1.0 by construction: target_width() rasterises a page to
        the viewport width less "horizontal_margin". A height fit is
        therefore a ratio against the page on screen -- its image is
        page_size()[1] layout units tall at this zoom, and the viewport can
        show its own height less the per-page chrome. That chrome is
        layout.chrome, which the viewer has corrected from a real reading
        (a drawn run's rows, _adopt_geometry), so this uses the measured
        figure rather than the 24-unit estimate it starts from.

        Fit-page is the smaller of the two, so a landscape page lands inside
        the window in both directions instead of hanging off its right edge.
        In a clone the width it is capped at is the clone's width fit, but
        never above the tab's (F-2): a narrower clone's page fits it, and a
        wider clone's Fit page does not cut the tab (attack 4-A).
        """
        # The view he is in: its width, its page, its height (F-FIT).
        place = viewer.place(self.view)
        if mode == "width":
            if place.tab:
                return 1.0
            # X-CLONE-FIT: the pages are one set, sized to the tab's width,
            # so in a clone the buffer's zoom is the clone's room over the
            # tab's, each its fit_room as target_width reads it (F-3; the
            # viewport less the host line's reserve and a side each way):
            # the page fits the clone, and Place.fit_x centres it. The
            # pages are that much wider or narrower in the tab.
            return V.fit_room(place.view) \
                / float(max(1, V.fit_room(viewer.tab_place.view)))
        image_height = viewer.layout.page_size(place.current_page())[1]
        room = place.viewport_extent()[1] - viewer.layout.chrome
        if image_height <= 0 or room <= 0:      # pragma: no cover
            return 1.0
        # On the device grid at a display scale (077: height_fit).
        zoom = viewer.height_fit(viewer.zoom * room / image_height,
                                 place.current_page(), room)
        if mode != "page":
            return zoom
        cap = 1.0 if place.tab else min(1.0, self._fit(viewer, "width"))
        return min(zoom, cap)


class PdfPaneGotoPageCommand(PdfPaneBase):

    def run(self, edit, page=None):
        viewer = self.loaded()
        if not viewer:
            return
        place = viewer.place(self.view)
        if page is not None:
            place.goto(int(page))
            return
        widget = sublime.show_input_panel(
            self.view.window(), "Go to page (1-%d):" % viewer.n_pages(),
            str(place.current_page() + 1),
            lambda text: self._go(place, text), None, None)
        V.select_panel_text(widget)

    def _go(self, place, text):
        try:
            place.goto(int(text.strip()))
        except ValueError:
            sublime.status_message("PdfPane: not a page number")


class PdfPaneGoBackCommand(PdfPaneBase):
    """Back to where a jump came from.

    A link, an outline entry, a forward search and "go to page" all move the
    reader somewhere they did not scroll to, and every other document reader
    lets them get back. Scrolling is not a jump and does not stack up.
    """

    def run(self, edit, forward=False, in_menu=False):
        viewer = self.loaded()
        if not viewer:
            return
        place = viewer.place(self.view)
        moved = place.go_forward() if forward else place.go_back()
        if not moved:
            sublime.status_message(
                "PdfPane: nothing to go %s to" % ("forward" if forward
                                                  else "back"))

    def is_enabled(self, forward=False, in_menu=False):
        viewer = self.viewer()
        place = viewer.place(self.view) if viewer is not None else None
        if place is None:
            return False
        return bool(place.forward if forward else place.back)

    def is_visible(self, forward=False, in_menu=False):
        """Shown always in the palette, only when useful in the MENU.

        The two surfaces want opposite things and `in_menu` is what tells
        them apart. In the command palette an entry that vanishes is worse
        than one that does nothing: the reader is searching for it by name,
        and a name that is not there reads as a package that cannot do it.
        In a right-click menu nobody is searching -- the entries are simply
        read -- so one that cannot act is a line of noise over the page.

        The palette's own bug is why the signature matters. The base class
        makes is_visible() mean is_enabled(), and the base signature takes
        no `forward`, so Sublime called it without one and "PdfPane:
        Forward" was shown or hidden according to the BACK stack -- going
        back empties that stack, so the entry disappeared from the palette
        in the same keystroke that filled the forward one. Every parameter
        a caller can pass has to be in every one of these signatures,
        `run` included, or the same class of fault comes back.
        """
        if self.viewer() is None:
            return False
        return self.is_enabled(forward) if in_menu else True


class PdfPaneStepPageCommand(PdfPaneBase):

    def run(self, edit, by=1):
        viewer = self.loaded()
        if viewer:
            place = viewer.place(self.view)
            place.goto(place.current_page() + 1 + int(by), remember=False)


class PdfPaneScrollCommand(PdfPaneBase):
    """Continuous scrolling, which the buffer shape otherwise rules out.

    One line per page means Sublime's own `move` by lines jumps a whole page
    and there is no keyboard scrolling at all in between. Moving the viewport
    directly also keeps the caret out of it, so nothing selects.

      {"by": "viewport", "amount": f}  f viewport heights, signed
      {"by": "page", "amount": n}      n pages, to a page's top, signed;
                                       -1 from a page's middle is that
                                       page's own top (Q-G)
      {"to": "start"} / {"to": "end"}  the first / the last page's top
      "across": true                   f viewport WIDTHS instead, sideways

    `across` is left and right (his call, 2026-09-23: *"We could even bind
    left and right to scroll left and right"*), and it is the same command
    with the other extent: the fraction, the clamp and the pending-restore
    rule are all viewer.scroll_by's, which is the one way this package
    moves the view. Only "viewport" takes it -- there is no page and no
    document end sideways.
    """

    def run(self, edit, by="viewport", amount=1.0, to=None, across=False):
        viewer = self.loaded()
        if not viewer:
            return
        place = viewer.place(self.view)
        if to in ("start", "end"):
            # His key spec: Home the first page's top, End the last page's
            # top, not the document's bottom. No back entry (call 36).
            place.goto(1 if to == "start" else viewer.n_pages(),
                       remember=False)
        elif by == "page":
            place.step_page(int(amount))
        elif across:
            place.scroll_by(float(amount) * self.view.viewport_extent()[0],
                            across=True)
        else:
            place.scroll_by(float(amount) * self.view.viewport_extent()[1])


class PdfPaneFindCommand(PdfPaneBase):
    """Search the document's text and highlight the matches on the page.

    There is deliberately no "match 3 of 47" here. A total means reading the
    structured text of every page that might match, and for a common word
    that is the whole document -- 68 MB and six seconds on a 338-page manual,
    against 6.7 MB and two for the index that finds the candidates. So this
    is find-next and find-previous, like most readers, and the status line
    says which page and which match on it.
    """

    def run(self, edit, query=None, from_key=False):
        viewer = self.loaded()
        if not viewer:
            return
        window = self.view.window()
        if window is None:
            return
        # This tab is what the panel searches from now on -- including for
        # a `query` handed in by another package, which searches through
        # the one entry point every find action ends in. Such a search is
        # not the find field's, so the next F3 searches the field's query
        # rather than stepping it (findui.act). No caller in the package.
        findui.note_active(self.view)
        if query is not None:
            if not findui.act(window, "research", query):
                # A tab on the prompt, which act leaves alone.
                findui.bar_for(window, create=True).search_for(viewer, query)
            return
        # Sublime's own panel, or the prompt for a tab the fallback sent
        # there (docs/PLAN.md, item 1, step 6).
        findui.open_find(self.view, viewer)

    def is_enabled(self, query=None, from_key=False):
        """`from_key` is what ctrl+f, ctrl+i and ctrl+shift+i pass (L-1).
        Disabled, a key bound to this does NOTHING on a PdfPane tab with no
        loaded document: its binding's context matches, so Sublime's own
        find never gets it, and a disabled command swallows the key (the
        dev rig's RIG-2 (a), 2026-11-17). So a key is enabled on a PdfPane
        tab or a clone of one, and run() says why it cannot search
        (loaded() -> say_not_ready). Never on a view that is no PdfPane
        tab's; the palette, with no `from_key`, keeps the greying."""
        if self.viewer() is not None:
            return True
        return bool(from_key) and bool(
            V.tab_of(self.view).settings().get("pdf_pane_path"))

    def is_visible(self, query=None, from_key=False):
        return self.viewer() is not None


class PdfPaneFindNextCommand(PdfPaneBase):
    """f3 / shift+f3 in a PdfPane tab, and the palette's Find next/previous.

    `from_key` is what the key bindings pass, and it exists because Sublime
    consults is_enabled before running a bound command: a False there
    swallows the key -- a matched binding whose command is disabled does
    nothing, and the next binding (for f3 Sublime's own find_next) never
    gets it (the dev rig's RIG-2 (a), 2026-11-17, measured for ctrl+f; the
    same dispatch). So a key is always enabled and findui.act decides: it
    walks, it re-finds the find field's query after escape dropped the
    search, and it opens find only when the field is empty (docs/PLAN.md,
    item 1, step 5).
    The palette passes no `from_key` and keeps the greying. A tab on the
    fallback walks as it did before B' (findui.Prompt.walk).
    """

    def run(self, edit, forward=True, from_key=False):
        viewer = self.loaded()
        window = self.view.window()
        if not viewer or window is None:
            return
        findui.note_active(self.view)
        if findui.fallback_reason(self.view):
            findui.bar_for(window, create=True).walk(self.view, viewer,
                                                     forward)
            return
        findui.act(window, "next" if forward else "prev")

    def is_enabled(self, forward=True, from_key=False):
        if from_key:
            return True
        viewer = self.viewer()
        return viewer is not None and viewer.search is not None


class PdfPaneFindStepCommand(sublime_plugin.TextCommand):
    """Walk the matches from whichever find UI is up.

    A TextCommand on the PANEL -- ours or Sublime's -- and not on the PDF
    tab, because the panel is what has the focus. Which is also why it looks
    the tab up through the window rather than through self.view.
    """

    def run(self, edit, forward=True):
        # A panel widget does not always report a window of its own.
        window = self.view.window() or sublime.active_window()
        findui.trace("pdf_pane_find_step ran (forward=%s)" % forward)
        # Inside PdfPane's own prompt, where enter must walk the matches
        # rather than dismiss the widget. "Inside" is asked of the live
        # Prompt and not of the widget's settings: one input view is shared
        # by every panel in the window, so the setting can outlive us --
        # see findui.Prompt.release().
        prompt = findui.prompt_owning(self.view)
        if prompt is not None and prompt.step(forward):
            return
        if findui.stale_mark(self.view):
            # Some other panel -- Go to page, Go to line, New Name -- is
            # wearing a mark we left behind. Take it off so the next press
            # reaches its own panel, and STOP: act below answers for the
            # whole window and would walk the PDF's search from a panel that
            # is asking for something else entirely.
            findui.trace("a stale find-prompt mark on this widget -- erased")
            findui.unmark(self.view)
            return
        if findui.act(window, "next" if forward else "prev"):
            return
        # Not a PdfPane tab behind the panel, so this press was never ours.
        # The binding is gated on Sublime's own two context keys and nothing
        # else -- deliberately, because a context key of ours is the part
        # that could not be made to work -- so it matches in every window
        # and it has to hand back what it took. find_next and find_prev with
        # no arguments is exactly what Sublime's own binding for these keys
        # runs, so nothing is taken from anyone.
        if window is not None:
            findui.trace("not ours -- handing the press back to Sublime")
            window.run_command("find_next" if forward else "find_prev")

    def is_enabled(self, forward=True):
        """Always. The decision belongs to run(), and only to run().

        This used to answer `findui.viewer_of(self.view.window())`, and it
        is the best candidate for why the binding never fired: over
        Sublime's find panel `self.view` is the WIDGET, whose window() may
        be None -- run() carries an `or sublime.active_window()` fallback
        for exactly that and this did not -- so it answered False, and a
        disabled command is a binding Sublime skips.

        Two of Sublime's own commands are written as though key dispatch
        does consult is_enabled, and would raise if it did not:
        Default/history_list.py:633 gates on a window and its run() indexes
        an empty list; Default/kill_ring.py:92 gates on a non-empty ring and
        its run() splits None. Both are bound context-free. So assume it is
        consulted -- the comment in on_query_context above saying otherwise
        cites nothing and is contradicted by those two.

        Answering True unconditionally is safe because run() already ends by
        handing an unrecognised press back to find_next, which is what
        Sublime's own binding for these keys runs. Answering False made that
        hand-back unreachable in precisely the case it was written for.
        """
        return True


def _find_all(window, view):
    """Find All from the palette or a menu: the list of every match, through
    findui.act like every find action. A tab on the prompt lists its own
    search (U1, his Q4: Prompt.find_all); a PdfPane tab with no document
    loaded says what Find says there (L7): the tab's own line, a clone
    resolved to its tab (L-1). A target still loading -- its Viewer has no
    layout -- says so too, before act, which would only say "nothing
    loaded" (review round 2)."""
    # This tab is what find searches from now on, as for Find, Find Next
    # and _find_first: every find command of ours names its own tab. A
    # Find All run on a tab not in front (a key of his own, the console's
    # view.run_command) listed nothing, or another tab's matches
    # (X-FINDALL-NOTARGET). An open that activates its tab makes it its
    # window's target already (findui.note_active records the view in
    # front, Viewer or not).
    if view is not None and V.viewer_of(view) is not None:
        findui.note_active(view)
    target = findui.target_of(window)
    loading = V.for_view(V.tab_of(target)) if target is not None else None
    if loading is not None and loading.layout is None:
        V.say_not_ready(target)
        return
    if findui.act(window, "all"):
        return
    target = findui.target_of(window)
    if target is not None and findui.fallback_reason(target):
        findui.bar_for(window, create=True).find_all(target)
        return
    here = V.tab_of(view) if view is not None else None
    if here is None or not here.settings().get("pdf_pane_path"):
        active = window.active_view() if window is not None else None
        here = V.tab_of(active) if active is not None else None
    if here is not None and (here.settings().get("pdf_pane_path")
                             or V.viewer_of(here) is not None):
        V.say_not_ready(here)
        return
    sublime.status_message(
        "PdfPane: Find All lists the matches in a PDF -- open one first")


class PdfPaneFindAllCommand(sublime_plugin.TextCommand):
    """Find All: list every match in the document (core/matches.py)."""

    def run(self, edit):
        _find_all(self.view.window() or sublime.active_window(), self.view)

    def is_enabled(self):
        return True


class PdfPaneNoReplaceCommand(sublime_plugin.WindowCommand):
    """The replace panel over a PdfPane tab: its find panel instead -- the
    prompt, for a tab on the fallback -- and NOTHING_TO_REPLACE. A window
    command, because a window command may only be replaced by one.

    THE ONE PLACE A PANEL IS SWAPPED for the find panel, so both doors into
    that leave the reader in the same state and say one thing. `swapped`
    names the panel that was up when a PDF tab BECAME the find panel's
    target (findui._swap_panel, his call 2026-09-23), where nothing was
    pressed and the message has to say what happened: SWAPPED_FOR_FIND.
    Without it this is ctrl+h, whose show_panel was replaced here, and the
    word is NOTHING_TO_REPLACE.
    """

    def run(self, swapped=None):
        message = NOTHING_TO_REPLACE if swapped is None else SWAPPED_FOR_FIND
        view = findui.target_of(self.window)
        viewer = V.viewer_of(view) if view is not None else None
        if viewer is not None and viewer.layout is not None:
            findui.open_find(view, viewer)
        if viewer is not None:
            # ON A KEYED VIEW STATUS, not the transient line (2026-09-23).
            # open_find lays the decoys and parks a NON-EMPTY selection one
            # tick later, and Sublime then describes that selection in the
            # status bar -- the same writer viewer.py's write_buffer had to
            # be taught about ("279 characters selected for the life of the
            # tab"). A transient status_message posted here was gone before
            # the reader could read it. The find panel's own key, so this
            # cannot wipe a held line that is still true (viewer.py,
            # FIND_STATUS_KEY).
            viewer.set_find_status(message)
        else:
            sublime.status_message(message)

    def is_enabled(self):
        return True


def _find_first(window, view=None):
    """Find All Under over a PdfPane tab: the find field's query searched
    from the first page and walked to its first match (his decision (b),
    2026-09-13), through findui.act like every find action. With the field
    empty, find opens, as F3 does; on a tab on the prompt, the prompt's
    search from the first page. `view` is the tab when the key was pressed
    there; from the hook it is the find field, or nothing."""
    if window is None:
        return
    if view is not None and V.viewer_of(view) is not None:
        findui.note_active(view)
    target = findui.target_of(window)
    viewer = V.viewer_of(target) if target is not None else None
    if viewer is None or viewer.layout is None:
        # Pressed on a PdfPane tab or clone with no loaded document: its
        # own line (L-1). From the find field over a target still loading:
        # the target's (attack-lines L3). With no target: nothing.
        held = V.viewer_of(view) if view is not None else None
        if view is not None and (held is None or held.layout is None) \
                and V.tab_of(view).settings().get("pdf_pane_path"):
            V.say_not_ready(view)
        elif viewer is not None:
            V.say_not_ready(target)
        return
    if findui.fallback_reason(target):
        findui.bar_for(window, create=True).first(target, viewer)
    else:
        findui.act(window, "first")


class PdfPaneFindFirstCommand(sublime_plugin.TextCommand):
    """alt+f3 (ctrl+super+g on macOS) in a PDF tab, and Find All Under
    replaced by the hook with the focus in the find field."""

    def run(self, edit):
        _find_first(self.view.window() or sublime.active_window(), self.view)

    def is_enabled(self):
        return True


class PdfPaneFindFirstWindowCommand(sublime_plugin.WindowCommand):
    """The same, where the hook replaced a window command."""

    def run(self):
        _find_first(self.window)

    def is_enabled(self):
        return True


class PdfPaneIgnoreCommand(sublime_plugin.TextCommand):
    """What a command that means nothing in a PdfPane tab becomes: nothing,
    and `message` on the status bar when there is one to give."""

    def run(self, edit, message=""):
        if message:
            sublime.status_message(message)

    def is_enabled(self, message=""):
        return True


class PdfPaneFindNativeAgainCommand(PdfPaneBase):
    """"PdfPane: Try the native find panel again": undoes a fallback to the
    prompt before the tab is reopened (docs/PLAN.md, item 1, step 6)."""

    def run(self, edit):
        sublime.status_message(findui.try_native_again(self.view))

    def is_enabled(self):
        return self.viewer() is not None and findui.fell_back(self.view)


class PdfPaneFindUnsupportedCommand(sublime_plugin.TextCommand):
    """What a find-panel control PdfPane cannot honour becomes.

    Not a no-op: silence is what a broken button looks like. Sublime's panel
    cannot have a control removed or greyed, so the control has to answer
    for itself.
    """

    def run(self, edit, what=""):
        sublime.status_message(
            "PdfPane: %s" % (what or "that is not something PdfPane's search "
                                     "can do"))

    def is_enabled(self, what=""):
        return True


class PdfPaneFindUnsupportedWindowCommand(sublime_plugin.WindowCommand):

    def run(self, what=""):
        sublime.status_message(
            "PdfPane: %s" % (what or "that is not something PdfPane's search "
                                     "can do"))

    def is_enabled(self, what=""):
        return True


class PdfPaneFindToggleCommand(sublime_plugin.TextCommand):
    """A mode key inside PdfPane's find prompt: alt+r, alt+c, alt+w.

    The same keys Sublime binds for the same three modes on its own panel,
    so there is one thing to remember rather than two. The prompt has no
    buttons to toggle -- it is one input line and nothing else -- so the
    caption is where the modes are shown, and flipping one rewrites it.
    """

    FLAGS = ("regex", "case", "whole_word")     # findui.Prompt.MODES

    def run(self, edit, flag="regex"):
        if flag not in self.FLAGS:
            return
        prompt = findui.prompt_owning(self.view)
        if prompt is not None:
            prompt.toggle(flag)
        elif findui.stale_mark(self.view):
            findui.unmark(self.view)

    def is_enabled(self, flag="regex"):
        return True


class PdfPaneFindRefocusCommand(sublime_plugin.TextCommand):
    """ctrl+f while PdfPane's find prompt is already open.

    Without it, ctrl+f there opens SUBLIME's find panel: our binding for
    ctrl+f is gated on setting.pdf_pane_view, a setting of the PDF's views,
    and the focused view is the prompt widget. So the binding does not
    match, Sublime's does, and you get a second search UI on top of the
    first.
    """

    def run(self, edit):
        prompt = findui.prompt_owning(self.view)
        if prompt is not None:
            prompt.reopen()
        elif findui.stale_mark(self.view):
            findui.unmark(self.view)

    def is_enabled(self):
        return True


class PdfPaneMenuFindCommand(sublime_plugin.TextCommand):
    """The find actions, on the right-click menu of a find input.

    MEASURED 2026-08-26: Sublime's context menu applies to the find panel's
    INPUT FIELD -- it is a real view -- while its BUTTONS raise only their
    own tooltip, because they are chrome. So the panel's dead buttons cannot
    be repaired, but a mouse user need not be stranded: this puts find next,
    find previous, count-every-match and the three modes one right-click
    away, on our own prompt as well as on Sublime's panel.

    A separate command rather than `is_visible` on the existing ones. Those
    are reached by key bindings, `is_enabled` on them is deliberately
    unconditional -- a False there is what cost three rounds in M7 -- and
    adding a second gate to a load-bearing command to satisfy a menu is how
    that bug would come back wearing a different hat.
    """

    DO = {"next": ("step", True), "prev": ("step", False),
          "all": ("all", None), "regex": ("toggle", "regex"),
          "case": ("toggle", "case"), "word": ("toggle", "whole_word")}

    def is_visible(self, do="next"):
        """Only on a find input, and only over a PdfPane tab.

        Menu entries have no context key, so this is the only gate one has,
        and an entry leaking into every right-click in the editor would be
        worse than no entry at all.
        """
        if do not in self.DO:
            return False
        window = self.view.window() or sublime.active_window()
        if window is None or findui.viewer_of(window) is None:
            return False
        return bool(findui.is_find_widget(self.view)
                    or findui.prompt_owning(self.view) is not None)

    def is_enabled(self, do="next"):
        return self.is_visible(do)

    def is_checked(self, do="next"):
        """The tick beside the three modes.

        They are STATES, and without a tick they read as actions: "Regular
        expressions" looks like something that happens when it is pressed.
        `"checkbox": true` in the menu file is what asks for this, and
        nothing in this package used either before.

        Off for the three ACTIONS -- find next, previous, count -- which
        carry no checkbox and never ask.
        """
        kind, arg = self.DO.get(do, (None, None))
        if kind != "toggle":
            return False
        window = self.view.window() or sublime.active_window()
        flags = findui.options(window)
        return bool(getattr(flags, arg, False))

    def run(self, edit, do="next"):
        kind, arg = self.DO.get(do, (None, None))
        window = self.view.window() or sublime.active_window()
        prompt = findui.prompt_owning(self.view)
        if kind == "step":
            if prompt is not None:
                prompt.step(arg)
            elif not findui.act(window, "next" if arg else "prev"):
                sublime.status_message("PdfPane: no PDF behind this panel")
        elif kind == "all":
            if prompt is not None:
                prompt.find_all()
            elif not findui.act(window, "all"):
                sublime.status_message("PdfPane: no PDF behind this panel")
        elif kind == "toggle":
            if prompt is not None:
                prompt.toggle(arg)
            else:
                # Sublime's own panel owns its toggles. Running its command
                # flips the one the panel shows, and the re-search that
                # follows lands on the decoys, where the new options are
                # read (findui.landed).
                window.run_command({"regex": "toggle_regex",
                                    "case": "toggle_case_sensitive",
                                    "whole_word": "toggle_whole_word"}[arg])


class PdfPaneFindDiagnosticsCommand(sublime_plugin.WindowCommand):
    """What the find plumbing knows and what it actually did.

    Written after three rounds of "it still does not work" in which the one
    unknown was always the same: which hop dropped it. This says so.
    """

    def run(self):
        report = findui.diagnostics(self.window)
        print(report)
        view = self.window.new_file()
        view.set_name("PdfPane find diagnostics")
        view.set_scratch(True)
        view.settings().set("word_wrap", False)
        view.run_command("append", {"characters": report})
        sublime.status_message("PdfPane: find diagnostics opened")

    def is_enabled(self):
        return True


class PdfPaneFindClearCommand(PdfPaneBase):
    """Take the highlights off. Bound to escape, since that is what a reader
    presses when they are done looking."""

    def run(self, edit):
        viewer = self.viewer()
        if viewer:
            findui.drop_search(self.view.window(), viewer)

    def is_enabled(self):
        viewer = self.viewer()
        return viewer is not None and viewer.search is not None


#: The menu rows' line where the menu handed no position (openinpdf rev 3,
#: 4.10): one sentence for both rows that act on the clicked spot, the
#: page's "Open the source of this line" and the .tex's "Show this line in
#: <name>". Never measured: every rig call carried an event.
NO_POSITION = ("PdfPane: that menu gave no position -- this build cannot "
               "say which line was clicked")

#: Where forward search runs: the key, the palette and the gesture (the
#: command's gate without `in_menu`, unchanged).
FORWARD_EXTENSIONS = (".tex", ".ltx", ".latex", ".rnw", ".dtx")

#: Where the .tex's menu row may show: FORWARD_EXTENSIONS less `.rnw`
#: (attack M8): knitr's and Sweave's sidecars name the generated .tex, so
#: a click there would nearly always answer "foo.Rnw is not part of
#: foo.pdf -- is this the right PDF?", a misleading hint. The key keeps
#: `.rnw` for a patched sidecar.
MENU_EXTENSIONS = (".tex", ".ltx", ".latex", ".dtx")


class MenuState:
    """What the .tex's menu row is at one opening (openinpdf rev 3, section
    2; findpdf rev 3.1, section 8): `row` the table's number (1-3 hidden;
    5-7 greyed: no SyncTeX data, the tool; 8 shown and enabled on a PDF; 9
    CHOOSE, "Show this line in a PDF…", enabled; 10 NOT-BUILT, 11 E1
    missing and 12 E2's root missing, greyed), `target` the PDF it names
    or None, `reason` a greyed row's words or None; `resolution` rule P's
    answer (findpdf.decide) and `facts` what it was decided on."""

    __slots__ = ("row", "target", "reason", "resolution", "facts")

    def __init__(self, row, target=None, reason=None, resolution=None,
                 facts=None):
        self.row, self.target, self.reason = row, target, reason
        self.resolution, self.facts = resolution, facts

    def __repr__(self):
        return "MenuState(%r, %r, %r)" % (self.row, self.target, self.reason)


#: The rows a click runs: a PDF (8) and the list (9).
ENABLED_ROWS = (8, 9)

#: A greyed row's words for E1 pointing nowhere and E2's missing root
#: (C20, M15's form), and NOT-BUILT's (his Q5).
E1_MISSING_WORDS = "pdf_pane_pdf points there, and it does not exist"
NOT_BUILT_WORDS = "not built yet"


def _menu_state(view):
    """The .tex's menu row for `view`, in the table's order, the cheap
    clauses first: a .py, an untitled buffer and synctex off cost no file
    system call (M6). Then rule P (findpdf.decide) on what the last look
    found -- memory, never a listing or a sidecar read here -- with only
    section 8's stats: the sibling's or the candidates' isfile, and on a
    target its isfile, its sidecars, one mtime and, for a remembered pick
    or the one build that lists the file, one stat of its main file (F6).
    A PDF in another location than the .tex's is not looked at (M4,
    widened): its name is shown, enabled, and the press checks it. The
    tool rows read the probe cache only, never a probe."""
    name = view.file_name()
    if not name:
        return MenuState(2)
    if not name.lower().endswith(MENU_EXTENSIONS):
        return MenuState(1)
    if not V.settings().get("synctex", True):
        return MenuState(3)
    facts = findpdf.capture(view, anchor=findpdf.anchor_of(
        view, view.settings().get("pdf_pane_pdf")))
    return _row_of(findpdf.decide(facts, findpdf.last_look(facts.key)),
                   facts)


def _row_of(res, facts):
    """Section 8's row for rule P's answer `res`."""
    if res.kind == findpdf.E1_MISSING:
        return MenuState(11, res.target, E1_MISSING_WORDS, res, facts)
    if res.kind == findpdf.E2_ROOT:
        return MenuState(12, None, "%%!TEX root names %s, which does not "
                         "exist" % res.reason, res, facts)
    if res.kind == findpdf.NOT_BUILT:
        return MenuState(10, res.target, NOT_BUILT_WORDS, res, facts)
    if res.kind == findpdf.CHOOSE:
        return MenuState(9, None, None, res, facts)
    target = res.target
    if res.unchecked:
        # Another location (C2-3): named, enabled, checked at the press.
        return MenuState(8, target, None, res, facts)
    if res.tier in ("record", "duse", "own", "E2b"):
        # A target the look found: it may have gone since (F6). "a PDF…"
        # is always true; the click's look gives the reason. Its main is
        # stat'ed for a record and D-USE only (section 8), and only in the
        # .tex's own location (M4): E2(b)'s main is the root, which E2(r)
        # stat'ed already.
        if not os.path.isfile(target) or (
                res.tier in ("record", "duse") and res.main
                and findpdf.same_place(res.main, facts.tex)
                and findpdf._stat_gone(res.main)):
            return MenuState(9, None, None, findpdf.Resolution(
                findpdf.CHOOSE, None, res.tier, look=True), facts)
    if V.synctex.newest_sidecar(target) is None:
        return MenuState(5, target, "it has no SyncTeX data", res, facts)
    if V.synctex_known(target)[0] == "absent":
        # Row 6 says the key's own words for the refusal (its tool line,
        # Viewer._sync_missing_tool): "synctex_path does not work",
        # "wsl_synctex_paths' Ubuntu entry does not work", "... could not
        # be started" -- the row and the key never name different causes
        # (the review's F1).
        refusal = V.synctex_refusal(target)
        trouble = R.tool_trouble([refusal]) if refusal is not None else ""
        if trouble:
            return MenuState(6, target, trouble, res, facts)
        return MenuState(7, target, "synctex was not found", res, facts)
    return MenuState(8, target, None, res, facts)


def _head(view):
    """The buffer's first 4 KB, where the magic comments are: the buffer,
    not the file, since the caret is usually in an edit not yet saved."""
    return view.substr(sublime.Region(0, min(view.size(), 4096)))


class _MenuSlot:
    """The one opening of the .tex's menu row that is current (section 2,
    "The slot"): `key` names it -- the view, its change count and the
    press's point -- `state` is _menu_state's latest answer for it, and
    `named` the PDF the caption showed (a path, not the words). Sublime
    asks is_enabled, description and is_visible at each opening, and
    is_enabled again at the click, just before run (RQ1 MEASURED, 4215 +
    4213). No time bound: the next right click overwrites it; the key, the
    palette and the gesture never read it."""

    key = None
    state = None
    named = None
    token = None


def _slot_key(view, event):
    event = event if isinstance(event, dict) else {}
    return (view.id(), view.change_count(), event.get("x"), event.get("y"),
            event.get("text_point"))


def _menu_slot(view, event, fresh):
    """The slot for this opening. `fresh` (is_enabled, at each opening and
    at the click): _menu_state again -- with the same key the state is
    replaced and `named` kept, with a new key the whole slot. Otherwise
    (description, is_visible) the slot's state on a key match, computed on
    a miss."""
    key = _slot_key(view, event)
    if _MenuSlot.key != key:
        _MenuSlot.key, _MenuSlot.named = key, None
        _MenuSlot.state = _menu_state(view)
        # The opening is a press (findpdf F1): where rule P needs a look,
        # one starts now (or the one running counts), and the click is
        # answered by it.
        _MenuSlot.token = _menu_look(_MenuSlot.state)
    elif fresh:
        _MenuSlot.state = _menu_state(view)
    return _MenuSlot


def _menu_look(state):
    """The look an opening starts where rule P needs one (the new tiers),
    its token; else None."""
    res = state.resolution
    if res is None or not res.look or state.facts is None:
        return None
    return findpdf.start(state.facts)


def _clicked_point(view, event):
    """The text point an event names, or None: its `text_point` (a menu's,
    RQ1), else the window point turned to text (a mousemap's carries only
    x and y, RQ8)."""
    if not isinstance(event, dict):
        return None
    point = event.get("text_point")
    if isinstance(point, int) and not isinstance(point, bool):
        return point
    try:
        return view.window_to_text((event["x"], event["y"]))
    except Exception:
        return None


def _join_wanted(source, target):
    """Whether a forward search's PDF should join the .tex's selection
    (openinpdf rev 3, 4.1): only while `source` is its window's active view
    (S5), and (a) no tab shows `target` -- the new tab then opens beside
    the .tex, new_file's ADD_TO_SELECTION in the active group -- or (b) its
    tab is in this window, in the .tex's group, and not selected. Never
    for a tab already selected, in another group (brought forward there
    alone, the .tex stays in sight in its own) or in another window (that
    tab answers, unraised). By where the PDF is, never by the route."""
    window = source.window()
    if window is None:
        return False
    active = window.active_view()
    if active is None or active.id() != source.id():
        return False
    tab = V.find_view(window, target)
    if tab is None:
        return True
    home = tab.window()
    if home is None or home.id() != window.id():
        return False
    group = window.get_view_index(tab)[0]
    if group < 0 or group != window.get_view_index(source)[0]:
        return False
    sheet = tab.sheet()
    return sheet is not None and sheet.id() not in {
        each.id() for each in window.selected_sheets_in_group(group)}


class PdfPaneForwardSearchCommand(sublime_plugin.TextCommand):
    """Show where a line of the .tex was typeset. Runs in the .tex, not the
    PDF: the line an explicit `line` names, else the clicked one (the
    `event` of the .tex's menu row or of a mousemap gesture), else the
    caret's.

    Four routes: a key of his, the palette (Default.sublime-commands),
    Example.sublime-mousemap's gesture, and the .tex's right-click row
    "Show this line in <name>" (Context.sublime-menu, `in_menu`; openinpdf
    rev 3). On every route a
    PDF with no tab opens beside the .tex, and one hidden in the .tex's
    group joins it (_join_wanted).

    There is deliberately no un-namespaced `jump_to_pdf` alias any more.
    LaTeXYZ's mousebinding calls that name and nothing on this machine
    provided it -- but LaTeXTools defines a `jump_to_pdf` of its own, with
    these very argument names, and Sublime resolves two classes of one name
    by load order. A package about to be published does not get to gamble
    with another package's command. Example.sublime-mousemap has the gesture
    bound to this command by its real name instead.

    The PDF is opened if it is not already open, because a forward search
    from a document you have not looked at yet is the commonest first use.
    """

    def want_event(self):
        """Opt in: the menu row and the gesture act on the clicked line."""
        return True

    def run(self, edit, pdf=None, line=None, keep_focus=True, event=None,
            in_menu=False):
        path = self.view.file_name()
        if not path:
            # is_enabled refuses a nameless view (and a disabled command
            # swallows its key, M7), so only a direct call of run() comes
            # here: nothing to say to anyone.
            return
        point = None
        if line is None:
            point = _clicked_point(self.view, event)
            if point is None and in_menu:
                return sublime.status_message(NO_POSITION)
        if point is None:
            # Read the selection once and tolerate its absence: a package
            # that clears it, a macro mid-run, a command invoked
            # programmatically with an explicit line -- none of those should
            # raise IndexError into the console and leave the keypress
            # looking dead.
            sel = self.view.sel()
            point = sel[0].end() if len(sel) else 0
        row, column = self.view.rowcol(point)
        if line is None:
            line = row + 1
            column = column + 1
        else:
            column = 1
        if in_menu:
            return self._menu_press(path, event, line, column, keep_focus)
        if not path.lower().endswith(MENU_EXTENSIONS):
            # `.rnw` stays outside the new tiers (C16): today's path.
            override = pdf or self.view.settings().get("pdf_pane_pdf")
            target = V.resolve_pdf(
                self.view.window(), path, _head(self.view), override,
                anchor=None if pdf else findpdf.anchor_of(self.view,
                                                          override))
            if target is None:
                return sublime.status_message(
                    "PdfPane: no PDF found for %s -- build it, or point at "
                    "it with %%!TEX root / \"pdf_pane_pdf\""
                    % os.path.basename(path))
            return self._search_on(path, target, line, column, keep_focus)
        facts = findpdf.capture(self.view, pdf, anchor=None if pdf else
                                findpdf.anchor_of(self.view, self.view
                                                  .settings().get(
                                                      "pdf_pane_pdf")))
        res = findpdf.decide(facts, findpdf.last_look(facts.key))
        if not res.look:
            return _act(self, res, facts, None, line, column, keep_focus)
        # Rule P needs a look (F1): the first one of this .tex to finish
        # after this press answers it, at most 5 s from now.
        findpdf.wait(findpdf.Press(self.view, facts, lambda look: _act(
            self, findpdf.decide(facts, look), facts, None, line, column,
            keep_focus)))

    def _menu_press(self, path, event, line, column, keep_focus):
        """The menu click (in_menu). The slot's state, as the click's
        is_enabled just computed it: a PDF the explicit tiers or the
        sibling decided runs at once, by the slot's rules (C9); one the
        look decides -- the record, D-USE, a main file's own PDF, the list
        -- waits for the opening's look (F1) and acts by F5's table on
        what the caption showed (`named`, read as the click starts)."""
        if _MenuSlot.key == _slot_key(self.view, event):
            state, named, token = _MenuSlot.state, _MenuSlot.named, \
                _MenuSlot.token
        else:
            state, named, token = _menu_state(self.view), None, None
        res = state.resolution
        if res is not None and res.look and state.row in ENABLED_ROWS:
            facts = state.facts
            findpdf.wait(findpdf.Press(self.view, facts, lambda look: _act(
                self, findpdf.decide(facts, look), facts, named or (
                    findpdf.CHOOSE_TOKEN if state.row == 9 else None),
                line, column, keep_focus), token=token))
            return
        target = self._menu_target(path, state, named)
        if target is False:
            return
        if target is None:
            # A state that is not row 8 (a direct call): the key's path,
            # whose lines answer.
            if res is not None and state.facts is not None:
                _act(self, res, state.facts, None, line, column, keep_focus)
            return
        if res is not None and res.unchecked:
            return _act(self, res, state.facts, None, line, column,
                        keep_focus)
        self._search_on(path, target, line, column, keep_focus)

    def _menu_target(self, path, state, named):
        """The menu click's PDF by the slot's rules: the target of the
        state the click's is_enabled just computed, with no second
        lookup -- or False, with the "menu showed" line, where another
        PDF is the .tex's now than the one the caption named (C9) -- or
        None: the key's path, whose lines answer (a state that is not row
        8, so not reachable by the measured order: a direct call)."""
        if named and named != findpdf.CHOOSE_TOKEN and state.target \
                and state.target != named:
            sublime.status_message(
                "PdfPane: the menu showed %s, but %s is the PDF for %s now "
                "-- right-click again"
                % (V.synctex.menu_name(named, path),
                   V.synctex.menu_name(state.target, path),
                   os.path.basename(path)))
            return False
        return state.target if state.row == 8 else None

    def _search_on(self, path, target, line, column, keep_focus):
        """The press on `target`, every route's: the forward line minted,
        the PDF opened or brought forward (joined, _join_wanted), the
        search at the landing, the keyboard back on the .tex if it is still
        where the hand-off put it."""
        source = self.view
        join = _join_wanted(source, target)
        # The press passed the command's checks: it is now the latest from
        # this view, and every answer to it goes on this view's bar too (the
        # forward line on the .tex). The focus is back here before any answer
        # comes, so the PDF's own line alone is on a bar nobody looks at.
        tell_source = V.forward_press(source)

        def ready():
            window = source.window() or sublime.active_window()
            view = V.find_view(window, target) if window else None
            viewer = V.for_view(view) if view is not None else None
            if view is None:
                # The tab is gone: he closed it while it loaded (an open's
                # ending is told at the close, the review's V-1). Nothing
                # failed, so nothing is said (the re-review's R-1).
                return
            if viewer is None:
                # L, and pin #7: a found tab with no Viewer (locked, kept)
                # says its own line, and KEEPS the focus -- a locked one is
                # asked there; keep_focus is not restored. (A loading one
                # takes the search as before.)
                return V.say_own_line(view)
            def show():
                # loud: this is a command the user pressed, so "it cannot
                # work and here is why" belongs in front of them, not in the
                # status bar where the first round of it went unread.
                viewer.forward_search(path, line, column, loud=True,
                                      tell_source=tell_source)
            # A kept press that is dropped instead of run tells its .tex
            # why (Viewer._tell_dropped reads it off the kept step).
            show.tell_source = tell_source

            def refocus():
                # Back to the .tex only while the keyboard is still where
                # the hand-off put it (openinpdf rev 3, 4.2): on the tab --
                # the search lands in the tab (X-CLONE-FWD) -- or, with the
                # tab in another window, still on the source (or the tab);
                # and only while Sublime's active window is still the
                # .tex's or the tab's own (the hand-off raised it there).
                # active_view() is per window, and focus_view in a
                # background window raises that window (rig F5, 4215 +
                # 4213), so without the second test a load that ended
                # after he went to another Sublime window pulled him back
                # (the review's F2). If he moved elsewhere while the PDF
                # loaded -- another tab or another window -- the keyboard
                # stays there: the old unconditional refocus yanked it and
                # could collapse his group (AS2).
                if not keep_focus or window is None \
                        or not source.is_valid():
                    return
                active = window.active_view()
                if active is None:
                    return
                home = view.window()
                front = sublime.active_window()
                if front is None or front.id() not in (
                        window.id(), (home or window).id()):
                    return
                if home is not None and home.id() == window.id():
                    still = active.id() == view.id()
                else:
                    still = active.id() in (source.id(), view.id())
                if still:
                    window.focus_view(source)

            # In `changed` it asks (Call 1), and the dialog's Reload keeps
            # the press; pressed while the tab reloads or a build writes
            # the PDF it is kept with no ask (master's on_stale). A kept
            # press runs once the reload lands, and the focus goes back to
            # the source now, as master's did at every press. A refusal
            # leaves the focus on the PDF, where its line is.
            if viewer.disk_allows("show this line", again=False,
                                  rerun=show):
                show()
                refocus()
            elif viewer.will_repeat(show):
                refocus()

        # open_at rather than V.open_pdf, so a forward search into an
        # encrypted document asks for its password like every other open.
        open_at(source.window(), target, on_ready=ready,
                add_to_selection=join)

    def is_enabled(self, pdf=None, line=None, keep_focus=True, event=None,
                   in_menu=False):
        if in_menu:
            return _menu_slot(self.view, event, fresh=True).state.row \
                in ENABLED_ROWS
        if not V.settings().get("synctex", True):
            return False
        name = self.view.file_name() or ""
        return name.lower().endswith(FORWARD_EXTENSIONS)

    def is_visible(self, pdf=None, line=None, keep_focus=True, event=None,
                   in_menu=False):
        if in_menu:
            return _menu_slot(self.view, event, fresh=False).state.row >= 5
        return self.is_enabled()

    def description(self, pdf=None, line=None, keep_focus=True, event=None,
                    in_menu=False):
        """The menu row's caption, "Show this line in <name>", where <name>
        is the PDF the click will use (synctex.menu_name), plus " -- " and
        the reason on a greyed row (his M15, 2026-12-07). Without `in_menu`
        nothing: the palette entry's caption names it."""
        if not in_menu:
            return None
        slot = _menu_slot(self.view, event, fresh=False)
        state = slot.state
        if state.row == 9:
            slot.named = findpdf.CHOOSE_TOKEN
            return "Show this line in %s" % findpdf.A_PDF
        if state.row == 12:
            return "Show this line in the PDF -- " + state.reason
        if state.target is None:
            return "Show this line in the PDF"
        slot.named = state.target
        caption = "Show this line in %s" % V.synctex.menu_name(
            state.target, self.view.file_name())
        if state.reason:
            caption += " -- " + state.reason
        return caption


# ------------------------------------------- the PDF of a .tex (findpdf)
#
# Design findpdf rev 3.1 (~/.claude-scratch/pdfpane/findpdf/design.md):
# rule P's answer acted on (F5), the list (section 9), Browse, a pick's
# check and memory (6.1), and the palette entry "PdfPane: Choose the PDF
# for this file…" (section 10). The look itself is findpdf's.

def _tex_name(facts):
    return os.path.basename(facts.tex)


def _line_of(res, facts):
    """The line a press says for NOT-BUILT, E1 missing and E2's missing
    root (section 11), naming the true source (C1-5)."""
    name = _tex_name(facts)
    if res.kind == findpdf.E1_MISSING:
        where = V.synctex.menu_name(res.target, facts.tex)
        if res.source == "argument":
            return ("PdfPane: the command's pdf argument points to %s, "
                    "which does not exist" % where)
        return "PdfPane: pdf_pane_pdf points to %s, which does not exist" \
            % where
    if res.kind == findpdf.E2_ROOT:
        return "PdfPane: %%!TEX root names %s, which does not exist" \
            % res.reason
    if res.kind == findpdf.NOT_BUILT:
        pdf = os.path.basename(res.target)
        if facts.root:
            return ("PdfPane: %s is not built yet -- build %s (the %%!TEX "
                    "root of %s)" % (pdf, os.path.basename(facts.root),
                                     name))
        return "PdfPane: %s is not built yet -- build %s" % (pdf, name)
    return None


def _act(cmd, res, facts, named, line, column, keep_focus):
    """A press's act on rule P's answer `res` (F5): `named` what the menu's
    caption showed -- a path, findpdf.CHOOSE_TOKEN for "a PDF…", or None
    (the key, the palette's forward search, the gesture)."""
    path = facts.tex
    said = _line_of(res, facts)
    if said is not None:
        return sublime.status_message(said)
    if res.kind == findpdf.CHOOSE:
        if named and named != findpdf.CHOOSE_TOKEN:
            sublime.status_message(
                "PdfPane: the menu showed %s, but %s -- choose its PDF"
                % (V.synctex.menu_name(named, path), res.reason or
                   "it is not the PDF for %s now" % _tex_name(facts)))
        return choose(cmd.view, facts, res, line=line, column=column,
                      keep_focus=keep_focus, cmd=cmd)
    target = res.target
    if named == findpdf.CHOOSE_TOKEN:
        # The caption said "a PDF…" and the look found one: the list, that
        # PDF first and preselected (F5, row 2).
        return choose(cmd.view, facts, res, line=line, column=column,
                      keep_focus=keep_focus, cmd=cmd, first=target)
    if named and target != named:
        return sublime.status_message(
            "PdfPane: the menu showed %s, but %s is the PDF for %s now -- "
            "right-click again" % (V.synctex.menu_name(named, path),
                                   V.synctex.menu_name(target, path),
                                   _tex_name(facts)))
    if res.unchecked:
        # Another location (C2-3): checked here, on a worker.
        def exists():
            return os.path.isfile(target)

        def then(found):
            if found:
                if res.record is not None:
                    findpdf.touch(facts.key)
                cmd._search_on(path, target, line, column, keep_focus)
            elif res.tier == "E1":
                sublime.status_message(_line_of(findpdf.Resolution(
                    findpdf.E1_MISSING, target, "E1"), facts)
                    if res.source != "argument" else _line_of(_argument(
                        target), facts))
            else:
                sublime.status_message("PdfPane: %s does not exist"
                                       % V.synctex.menu_name(target, path))
        return findpdf.bounded(cmd.view, V.synctex.menu_name(target, path),
                               exists, then)
    if res.record is not None:
        findpdf.touch(facts.key)
    cmd._search_on(path, target, line, column, keep_focus)


def _argument(target):
    res = findpdf.Resolution(findpdf.E1_MISSING, target, "E1")
    res.source = "argument"
    return res


#: The list's annotations (section 9).
ANNOTATIONS = {
    "unknown": "its SyncTeX data could not be read",
    "nodata": "no SyncTeX data",
    "unnamed": "its SyncTeX data does not name this file's path",
    "foreign": "its SyncTeX names files in another encoding",
}


def _item(trigger, details, annotation):
    try:
        return sublime.QuickPanelItem(trigger, details=details,
                                      annotation=annotation)
    except Exception:
        return [trigger, " -- ".join([d for d in details if d]
                                     + ([annotation] if annotation else []))]


def _ordered(builds, key):
    return sorted(builds, key=lambda b: (not b.tab, b.distance,
                                         os.path.basename(b.pdf).casefold(),
                                         b.pdf))


def list_rows(facts, look, res, palette=False, first=None):
    """The list's rows (section 9): [(item, action, preselectable)],
    action ("pdf", path), ("browse",) or ("forget",)."""
    tex, key = facts.tex, facts.key
    name = _tex_name(facts)
    record = findpdf.record_of(key)
    check = look.record_check if look is not None else None
    builds = list(look.builds) if look is not None else []
    if res is not None and res.limited:
        allowed = set(res.limited)
        builds = [b for b in builds if b.pdf in allowed]
    listing = [b for b in builds if b.lists and not b.orphan]
    unknown = [b for b in builds if b.unknown]
    orphans = [b for b in builds if b.orphan]
    others = [b for b in builds if b not in listing and b not in unknown
              and b not in orphans]
    section1 = _ordered(listing, key) + _ordered(unknown, key) + \
        _ordered(orphans, key)
    section2 = sorted(others, key=lambda b: (b.distance, os.path.basename(
        b.pdf).casefold(), b.pdf))
    shown = [b.pdf for b in section1 + section2]
    rows = []

    def row(pdf, annotation, pickable):
        details = [pdf]
        if record is not None and record["pdf"] == pdf:
            note = "chosen before"
            if check is not None and check.pdf == pdf and not check.valid:
                note += " -- " + check.reason
            details.append(note)
        rows.append((_item(V.synctex.menu_name(pdf, tex), details,
                           annotation), ("pdf", pdf), pickable))

    for build in section1:
        if build.orphan:
            row(build.pdf, "built from %s, which is gone"
                % os.path.basename(build.main or "its main file"), False)
        elif build.unknown:
            row(build.pdf, ANNOTATIONS["unknown"], False)
        else:
            row(build.pdf, "", True)
    for build in section2:
        if build.sidecar is None:
            row(build.pdf, ANNOTATIONS["nodata"], False)
        elif build.foreign:
            row(build.pdf, ANNOTATIONS["foreign"], False)
        else:
            row(build.pdf, ANNOTATIONS["unnamed"], False)
    if record is not None and record["pdf"] not in shown and (
            res is None or not res.limited):
        row(record["pdf"], "", False)
    if first is not None:
        at = next((i for i, r in enumerate(rows) if r[1] == ("pdf", first)),
                  None)
        picked = rows.pop(at) if at is not None else (
            _item(V.synctex.menu_name(first, tex), [first], ""),
            ("pdf", first), True)
        rows.insert(0, (picked[0], picked[1], True))
    rows.append((_item("Browse for the PDF of %s%s" % (
        name, V.synctex.ELLIPSIS), [], ""), ("browse",), False))
    if palette and record is not None:
        rows.append((_item("Forget the PDF chosen for %s (%s)" % (
            name, V.synctex.menu_name(record["pdf"], tex)), [], ""),
            ("forget",), False))
    return rows


def preselect(rows):
    """The first pickable build (neither unknown nor an orphan, never a
    no-data row), else Browse (his decision)."""
    for i, (_item_, action, pickable) in enumerate(rows):
        if pickable and action[0] == "pdf":
            return i
    for i, (_item_, action, _p) in enumerate(rows):
        if action[0] == "browse":
            return i
    return 0


def choose(view, facts, res, line=None, column=None, keep_focus=True,
           cmd=None, palette=False, first=None):
    """The list (section 9), on the answering look; a pick runs one tick
    after the panel closes."""
    look = findpdf.last_look(facts.key)
    rows = list_rows(facts, look, res, palette=palette, first=first)
    only_browse = all(action[0] == "browse" for _i, action, _p in rows)
    if only_browse:
        # C23: nothing to list, no record: the dialog at once.
        return browse(view, facts, res, line, column, keep_focus, cmd,
                      palette)
    name = _tex_name(facts)
    if palette:
        placeholder = "Choose the PDF for %s" % name
    else:
        placeholder = "Show %s:%d in which PDF?" % (name, line or 1)
        if res is not None and res.tier == "record" and res.reason:
            # The record went stale: V's reason in front.
            placeholder = "%s -- %s" % (res.reason, placeholder)
    window = view.window() or sublime.active_window()
    if window is None:
        return

    def picked(index):
        if index < 0:
            # Escape: nothing remembered, jumped or said (C15).
            return findpdf.cancel(view)
        action = rows[index][1]
        sublime.set_timeout(lambda: _picked(view, facts, res, action, line,
                                            column, keep_focus, cmd,
                                            palette), 0)
    sublime.show_quick_panel(window, [r[0] for r in rows], picked, 0,
                             preselect(rows), None, placeholder)


def _picked(view, facts, res, action, line, column, keep_focus, cmd,
            palette):
    if action[0] == "browse":
        return browse(view, facts, res, line, column, keep_focus, cmd,
                      palette)
    if action[0] == "forget":
        def work():
            return findpdf.forget(facts.key)

        def then(_ok):
            sublime.status_message(
                "PdfPane: %s has no chosen PDF now -- the next search looks "
                "for it again" % _tex_name(facts))
        return findpdf.bounded(view, _tex_name(facts), work, then)
    pick(view, facts, res, action[1], line, column, keep_focus, cmd, palette)


#: A pick of a PDF with no SyncTeX data (his decision, relayed).
NO_DATA_PICK = "PdfPane: that PDF has no SyncTeX data -- build with -synctex=1"


def pick(view, facts, res, pdf, line, column, keep_focus, cmd, palette):
    """A pick (6.1), checked on a worker within F2/F3's bound: no data --
    not stored, his line, no jump; the same as rule P's own answer with no
    record -- not stored; otherwise stored with `listed` and `main`. Then
    the jump (a forward route) or the palette's line."""
    key = facts.key
    record = findpdf.record_of(key)
    own = res.target if res is not None and res.kind == findpdf.TARGET \
        and record is None else None

    def work():
        sidecar = V.synctex.newest_sidecar(pdf)
        if sidecar is None:
            return "nodata"
        if own is not None and savenet.names_the_pdf(
                V.synctex.respell(pdf), V.synctex.respell(own)) in (
                    "exact", "same file"):
            return "same"
        inputs = V.synctex.sidecar_inputs(sidecar)
        listed = V.synctex.input_lists(inputs, key, sidecar) \
            == V.synctex.LISTS
        main = V.synctex.main_state(V.synctex.main_path(
            inputs, sidecar)) == V.synctex.PRESENT
        findpdf.remember(key, pdf, listed, main)
        return "stored"

    def then(outcome):
        if outcome is None:
            return
        if outcome == "nodata":
            return sublime.status_message(NO_DATA_PICK)
        if palette:
            return sublime.status_message(
                "PdfPane: %s's PDF is %s now"
                % (_tex_name(facts), V.synctex.menu_name(pdf, facts.tex)))
        if cmd is not None:
            cmd._search_on(facts.tex, pdf, line, column, keep_focus)
    findpdf.bounded(view, V.synctex.menu_name(pdf, facts.tex), work, then)


def browse(view, facts, res, line, column, keep_focus, cmd, palette,
           why=None):
    """Browse… (section 9): Sublime's file dialog from the .tex's folder;
    a str or a list back; a non-.pdf refused and the dialog opened again;
    Cancel does nothing."""
    if why:
        sublime.status_message(why)

    def picked(chosen):
        if isinstance(chosen, (list, tuple)):
            chosen = chosen[0] if chosen else None
        if not chosen:
            return
        if not chosen.lower().endswith(".pdf"):
            return browse(view, facts, res, line, column, keep_focus, cmd,
                          palette, "PdfPane: %s is not a PDF -- choose a "
                          ".pdf" % os.path.basename(chosen))
        pick(view, facts, res, chosen, line, column, keep_focus, cmd,
             palette)
    sublime.open_dialog(picked, [("PDF", ["pdf"])],
                        os.path.dirname(facts.tex))


def _source_line(res, facts):
    """Section 10's line naming the true source of an explicit tier."""
    name = _tex_name(facts)
    if res.tier == "E1":
        if res.source == "project" and facts.project_file:
            return ("pdf_pane_pdf in %s decides the PDF of %s -- change it "
                    "there" % (os.path.basename(facts.project_file), name))
        return ("the pdf_pane_pdf setting decides the PDF of %s -- change "
                "it where it is set" % name)
    # The output_directory line decides where it alone is declared, or
    # where the PDF was found in it (F-3: never a root line the file has
    # not got).
    in_out = res.target is not None and os.path.dirname(
        os.path.normpath(res.target)) == os.path.normpath(facts.out_dir or "")
    if facts.out_dir and (not facts.root or res.target is None or in_out):
        return ("the %%!TEX output_directory line of %s decides its PDF -- "
                "change it there" % name)
    return "the %%!TEX root line of %s decides its PDF -- change it there" \
        % name


#: SyncTeX status' words for the rule that decided (findpdf section 5).
_TIER_WORDS = {"E1": "pdf_pane_pdf", "E2a": "the %!TEX lines",
               "E2b": "the %!TEX root's build", "record": "chosen in PdfPane",
               "sibling": "the PDF beside it",
               "duse": "the one build nearby that lists it",
               "own": "its own name"}


class PdfPaneChoosePdfCommand(sublime_plugin.TextCommand):
    """"PdfPane: Choose the PDF for this file…" (findpdf section 10): the
    list, or the line that names what decides; a pick is remembered, never
    jumped to; Forget drops the record."""

    def is_visible(self):
        return findpdf.wanted(self.view)

    def is_enabled(self):
        return self.is_visible()

    def run(self, edit):
        view = self.view
        facts = findpdf.capture(view, anchor=findpdf.anchor_of(
            view, view.settings().get("pdf_pane_pdf")))
        findpdf.wait(findpdf.Press(view, facts, lambda look: self._answer(
            facts, look), full=True))

    def _answer(self, facts, look):
        view = self.view
        res = findpdf.decide(facts, look)
        record = findpdf.record_of(facts.key)
        explicit = res.tier in ("E1", "E2a") or (
            res.tier == "E2b" and not res.limited) or res.kind in (
                findpdf.E1_MISSING, findpdf.E2_ROOT)
        if explicit:
            line = _source_line(res, facts)
            if record is None:
                return sublime.status_message("PdfPane: " + line)
            rows = [(_item("Forget the PDF chosen for %s (%s)" % (
                _tex_name(facts), V.synctex.menu_name(record["pdf"],
                                                      facts.tex)), [], ""),
                ("forget",), False)]
            window = view.window() or sublime.active_window()

            def picked(index):
                if index < 0:
                    return findpdf.cancel(view)
                sublime.set_timeout(lambda: _picked(
                    view, facts, res, ("forget",), None, None, True, None,
                    True), 0)
            return sublime.show_quick_panel(window, [r[0] for r in rows],
                                            picked, 0, 0, None, line)
        choose(view, facts, res, palette=True)


class PdfPanePageClickCommand(PdfPaneBase):
    """A press on a page, told where it landed.

    Reached from a phantom's `subl:` href, which minihtml runs as a command
    -- and a command that opts in with want_event() is handed
    `{'button', 'modifier_keys', 'x', 'y'}`. That is the finding M8 rests
    on: before it, an anchor could only say *that* it had been pressed, so
    every distinguishable place needed an anchor of its own carrying an
    index, and a page needed 76 to 103 of them.

    x/y are WINDOW coordinates. Measured, not assumed: a press at (563.5,
    333.5) converted to layout (220.5, 18999.5) against a viewport at y
    18700.0, and 18999.5 - 18700.0 + the tab chrome is 333.5. So the
    conversion is `view.window_to_layout` and it is exact -- see the
    self-check's section 15, which prints all three numbers beside the raw
    event so one press can say so again on another machine.

    The view is why this lives here rather than in `viewer.py`: the
    conversion needs one, and everything after it is arithmetic the pure
    modules do.
    """

    def want_event(self):
        """Opt in. Without this, Command.filter_args deletes the event
        before run() is ever called -- see sublime_plugin.py."""
        return True

    #: What a binding may ask for. "auto" reads the modifiers, the others
    #: say what the gesture means and ignore them.
    ACTIONS = ("auto", "focus", "source")

    def clicked(self, event):
        """The view a press on a page landed in, or None.

        A phantom's `subl:` command runs in the window's front view,
        whichever view of the buffer was clicked, and the press names no
        view; but its window point lies inside exactly one view's viewport,
        the clicked one's (rig "Phantom click across views", PdfPane off,
        6/6). So every view on screen is asked, by its own
        window_to_layout.

        On screen means, per group, its selected sheets and its active view.
        Side by side and File > Split View put both sheets in ONE group, and
        `active_view_in_group` names only the focused one, so a press in the
        other fell back to the front view: the first click on a link only
        took the focus, and a press in a Split View clone did nothing (his
        report and rig fs-links, 2026-11-17). A selected but unfocused sheet
        reports its own on-screen geometry (the same run). A sheet without a
        view (an image) is skipped; one not selected (a background tab) is
        never asked, since its geometry goes stale while hidden.
        """
        window = self.view.window()
        if window is None or event is None:
            return None
        point = (event["x"], event["y"])
        for group in range(window.num_groups()):
            # The selection in tab order, then the active view. The order
            # matters only with stale geometry: the panes on screen do not
            # overlap (inferred from fs-links' geometry), so at most one of
            # them holds the point.
            views = [sheet.view()
                     for sheet in window.selected_sheets_in_group(group)]
            views.append(window.active_view_in_group(group))
            for view in views:
                if view is None:
                    continue
                x, y = view.window_to_layout(point)
                left, top = view.viewport_position()
                width, height = view.viewport_extent()
                if left <= x < left + width and top <= y < top + height:
                    return view
        return None

    def pressed(self, event):
        """(the Viewer, the clone of its tab pressed or None). With no view
        found, this one's, as before. A clone of a tab not loaded: none."""
        view = self.clicked(event) or self.view
        viewer = V.viewer_of(view)
        if viewer is None:
            return None, None
        return viewer, None if viewer.place(view).tab else view

    def is_enabled(self, event=None):
        return self.pressed(event)[0] is not None

    def run(self, edit, event=None, action="auto"):
        viewer, clone = self.pressed(event)
        if viewer is None:
            return
        place = viewer.place(clone) if clone is not None else None
        place = place or viewer.tab_place
        if action not in self.ACTIONS:
            # A typo in someone's mousemap, which is otherwise silent: the
            # gesture would quietly do the default thing forever.
            self.view.set_status(
                "pdfpane_err",
                "PdfPane: unknown click action %r -- expected one of %s"
                % (action, ", ".join(self.ACTIONS)))
            action = "auto"
        if event is None:
            # Loud, because this is the one failure the reader would
            # otherwise experience as "clicking the page does nothing", and
            # from the outside that is indistinguishable from a hotspot that
            # was never drawn. The two have opposite fixes.
            V.debug("page click arrived with NO event -- want_event() is not "
                    "being honoured on this build; the press cannot be "
                    "placed")
            return place.take_focus()
        try:
            x, y = place.window_to_layout((event["x"], event["y"]))
        except Exception as e:
            V.debug("page click carried no usable position (%r): %s"
                  % (event, e))
            return place.take_focus()
        viewer.click(x, y, event.get("modifier_keys"),
                     event.get("button", 1), action, place)


class PdfPaneIndexNoteCommand(PdfPaneBase):
    """The menu's first row while the pressed page waits for the index:
    "Indexing ... page 900: source lookup follows" (design v4.1 10.10, his
    choice of "one at the top") -- or for its picture scan, which to him
    is indexing too (his decision of 2026-11-13): "Indexing ... page 900:
    Image follows", the same row and the same word.

    Information, not an action, and said only while it is true -- see
    `Viewer.indexing` and `Viewer.scan_coming`. The entries below it keep
    their own gating: while a page is unindexed `text_near` answers None,
    so Highlight and the Copy units are shown, and rightly, because their
    clicks read the page themselves. So the row names only what WAITS.
    While the page waits for its index chunk, that is the source lookup,
    whose click says "that page is not indexed yet", and Copy > Image,
    which waits for the page's scan, and the scan for the page's index
    chunk: named where `pictures_possible()` (design v4.1 10.10). Once the
    chunk has landed and the scan is still to come, Image alone: the
    source lookup answers by then. Naming nothing, it says only the
    page.

    The editor draws a disabled context-menu row greyed, with its
    `description()` re-read at every open and handed the press's event
    (rig job J-I, 4215 and 4213, 2026-11-09). `WORDING` is the one place
    the ellipsis is written.
    """

    #: The row's first words. The pressed page follows them, 1-based.
    WORDING = "Indexing …"

    def want_event(self):
        return True

    #: The row over a page still showing the previous build (keep the old
    #: pages; his wording, 2026-12-01): every point entry below waits for
    #: its new raster. While nothing redraws it yet (the PDF on disk not
    #: complete, or changing), the row says why instead (WAITING,
    #: Viewer.kept_waits).
    REDRAWING = "Redrawing …"
    WAITING = "Waiting …"

    def _pressed_page(self, event):
        return self.raw_page(event)

    def is_visible(self, event=None):
        viewer = self.viewer()
        page = self._pressed_page(event)
        shown = (viewer is not None and page is not None
                 and (viewer.redrawing(page) or viewer.indexing(page)
                      or viewer.scan_coming(page)))
        # For description(), which may be handed no event -- see
        # _MENU_TARGET. Only a call that HAS one says what was pressed.
        if event is not None:
            _MENU_TARGET[("index_note", self.view.id())] = \
                page if shown else None
        return shown

    def is_enabled(self, event=None):
        # Never: there is nothing to do. The editor draws it greyed, as a
        # row that informs (rig job J-I, measured on 4215 and 4213).
        return False

    @staticmethod
    def _waiting(viewer, page):
        """What waits on `page`, by the predicates that show the row, asked
        again now: the scan is booked on the text worker and can land
        between is_visible and description (review 13's F1), and the row
        must never name what no longer waits -- it then says the page
        alone. While the page waits for its index chunk: Image where it
        can show (pictures_possible), and the source lookup where SyncTeX
        is usable; once indexed, with its scan still to come, Image alone;
        else nothing."""
        if viewer is None or page is None:
            return []
        if viewer.indexing(page):
            return ((["Image"] if V.pictures_possible(viewer.backend)
                     else [])
                    + (["source lookup"] if viewer.sync_usable() else []))
        if viewer.scan_coming(page):
            return ["Image"]
        return []

    def description(self, event=None):
        page = self._pressed_page(event)
        if page is None:
            page = _MENU_TARGET.get(("index_note", self.view.id()))
        viewer = self.viewer()
        if page is not None and viewer is not None \
                and viewer.redrawing(page):
            # A page not drawn yet waits for the poll, not for the file.
            waits = viewer.kept_waits() if viewer.drawn(page) else None
            if waits:
                return "%s page %d: %s" % (self.WAITING, page + 1, waits)
            return "%s page %d" % (self.REDRAWING, page + 1)
        row = (self.WORDING if page is None
               else "%s page %d" % (self.WORDING, page + 1))
        waiting = self._waiting(self.viewer(), page)
        if not waiting:
            return row
        return "%s: %s %s" % (row, V.Viewer._and_list(waiting),
                              "follows" if len(waiting) == 1 else "follow")

    def run(self, edit, event=None):
        # Disabled, so never reached; if an editor calls it anyway, the row
        # still does nothing.
        return


class PdfPaneHighlightHereCommand(PdfPaneBase):
    """Right-click a word, choose this, and it is highlighted.

    Nothing is written to the document here. The mark is PENDING: the tab
    goes modified, the dot appears, and `ctrl+s` is what commits it. That is
    deliberate and it is the whole reason this feature is defensible in a
    package whose every other instinct is to keep writes off the reader's
    file -- a mark must be an act, never a side effect of a click.

    The word geometry is not cached. `Line.chars` comes from the XML text,
    which the viewer reads per page and drops, so this fetches one page's
    worth on a thread -- ~7.5 KB and ~0.12 s, once, for a deliberate
    gesture.
    """

    def want_event(self):
        return True

    def _under(self, event):
        """(viewer, the highlight under the pointer or None)."""
        viewer = self.viewer()
        if viewer is None or event is None or viewer.layout is None:
            return viewer, None
        try:
            x, y = self.layout_point(event)
        except Exception:
            return viewer, None
        hit = viewer.layout.point_pt(x, y, viewer.paper_left())
        if hit is None:
            return viewer, None
        annot = viewer.annot_at(hit[0], hit[1], hit[2])
        return viewer, annot if annot is not None \
            and annot.kind == "Highlight" else None

    def is_visible(self, event=None):
        viewer = self.viewer()
        if viewer is None or not viewer.backend.supports_annotations \
                or not viewer.backend.supports_stext:
            return False
        _v, annot = self._under(event)
        _MENU_TARGET[("highlight", self.view.id())] = annot
        # There has to be TEXT under the pointer, not merely a page. This
        # asked the weaker question because the stronger one was thought to
        # need a subprocess; it needs the row geometry the index already
        # holds. See `text_under`.
        #
        # So "Highlight this word" no longer appears over a margin, which
        # is where it was first reported (2026-08-28, over the grey space
        # beside the paper) and where it stayed on blank paper afterwards.
        return self.text_under(event) is not False

    def _held(self, event):
        viewer, annot = self._under(event)
        if annot is None:
            annot = _MENU_TARGET.get(("highlight", self.view.id()))
        return viewer, annot

    def is_enabled(self, event=None):
        if not self.is_visible(event):
            return False
        # Over a saved highlight the file locks, its removal is refused:
        # greyed, with the reason (his decision 2026-11-26).
        viewer, annot = self._held(event)
        return not (viewer and viewer.refusal(annot, "remove"))

    def description(self, event=None):
        viewer, annot = self._held(event)
        if annot is None:
            return "Highlight this word"
        # A word already highlighted cannot be highlighted again, so the
        # entry that would refuse offers the opposite instead.
        return ("Remove this highlight" if viewer is None
                or not viewer.is_pending(annot) else
                "Take this highlight back") + _lock_reason(viewer, annot,
                                                           "remove")

    def run(self, edit, event=None):
        if V.reading_back(self.tab()):
            return V.say_reading_back(self.tab())   # none mid-save, mid-read
        if self.said_redrawing(event, "highlight text", mark=True):
            return
        viewer = self.loaded()
        if viewer is None:
            return
        if event is None:
            return sublime.status_message(
                "PdfPane: that menu gave no position, so there is no word "
                "to highlight")
        _v, annot = self._under(event)
        if annot is not None:
            refused = viewer.refusal(annot, "remove")
            if refused:
                return sublime.status_message(refused)
            return viewer.remove_annotation(annot)
        try:
            x, y = self.layout_point(event)
        except Exception as e:
            return V.debug("highlight press carried no position: %s" % e)
        if not viewer.disk_allows("highlight text", mark=True):
            return
        viewer.highlight_at(x, y)


class PdfPaneCopyCommand(PdfPaneBase):
    """Copy what is under the pointer: a word, a sentence, a link, a page.

    The page image cannot be selected -- it is an image, and minihtml
    delivers a press and never a drag -- so this is how text leaves a PDF
    here. Each unit is a separate menu entry rather than one that guesses,
    because a menu item must say what it will do before it does it.

    `page` is keyed to the page being READ, not the one pressed, and that
    is deliberate: it is the entry that is valid everywhere in the tab,
    including the grey space beside the paper where a press lands on no
    page at all. A submenu's parent carries no command and so cannot hide
    itself when every child is hidden -- measured in the editor
    2026-08-28 -- so `Copy` needs one child that is always right, and a
    placeholder would have been the worse answer.
    """

    UNITS = ("word", "line", "sentence", "paragraph", "note", "image",
             "link", "page")

    def want_event(self):
        return True

    def _point(self, event):
        """(viewer, page, x_pt, y_pt) for a press, or (viewer, None, ...)."""
        viewer = self.viewer()
        if viewer is None or event is None or viewer.layout is None:
            return viewer, None, 0.0, 0.0
        try:
            x, y = self.layout_point(event)
        except Exception:
            return viewer, None, 0.0, 0.0
        hit = viewer.layout.point_pt(x, y, viewer.paper_left())
        if hit is None:
            return viewer, None, 0.0, 0.0
        return viewer, hit[0], hit[1], hit[2]

    def _link_under(self, event):
        viewer, page, x_pt, y_pt = self._point(event)
        if viewer is None or page is None:
            return None
        index = viewer._link_at(page, x_pt, y_pt)
        if index is None:
            return None
        link = viewer.links_by_page.get(page, [])[index]
        return link.uri or None

    def _note_under(self, event):
        """The text of the annotation under the pointer, or None.

        The cheapest entry in this menu: `annot_at` is a cached lookup and
        `text_of` already accounts for an edit that has not been saved, so
        unlike a word or a line this costs no page fetch at all. The gate
        is the one the tooltip and the panel already use -- an annotation
        with nothing to say is fully drawn by the page image and offers
        nothing to copy.
        """
        viewer, page, x_pt, y_pt = self._point(event)
        if viewer is None or page is None:
            return None
        annot = viewer.annot_at(page, x_pt, y_pt)
        if annot is None:
            return None
        return viewer.text_of(annot).strip() or None

    def _picture_under(self, event):
        """The picture under the press, or None: Copy > Image's gate
        (design v4 4.3 as v4.1 10.11 left it, his decision of 2026-11-10):
        the backend scans pictures and the platform has a clipboard route
        (`pictures_possible`, total and cached, 10.4); the pressed page is
        scanned; a picture is under the point with no layer over it. Text
        in front does not hide it: Image and the text entries do not block
        each other. Read through `_point`, so a clone's press is mapped by
        its own rows (Place.window_to_layout)."""
        viewer, page, x_pt, y_pt = self._point(event)
        if viewer is None or page is None:
            return None
        if not V.pictures_possible(viewer.backend):
            return None
        return viewer.picture_at(page, x_pt, y_pt)

    def is_visible(self, unit="word", event=None):
        viewer = self.viewer()
        if viewer is None:
            return False
        if unit == "image":
            return self._picture_under(event) is not None
        if unit == "page":
            # Always, and that is its job: it is what keeps the submenu
            # from opening onto nothing.
            return True
        if unit == "link":
            return self._link_under(event) is not None
        if unit == "note":
            return self._note_under(event) is not None
        if not viewer.backend.supports_stext:
            return False
        # The text units need TEXT under the pointer, not just a page. Off
        # the paper there is nothing to take, and neither is there on the
        # blank half of a page -- an entry that would refuse must not be
        # offered, and four of them offering to copy a margin is the menu
        # claiming things about the document that are not true.
        #
        # Reported from the editor 2026-08-29: "The copy submenu shows
        # always line, word, sentence, paragraph. I thought it is dynamic."
        #
        # `text_near` answers from the row geometry the index already
        # keeps -- no page fetch, which a menu could not wait for anyway.
        # None means that page is not indexed yet, and then the entry is
        # SHOWN: hiding it on a freshly opened document and restoring it
        # seconds later looks broken in the way an empty menu does.
        return self.text_under(event) is not False

    def is_enabled(self, unit="word", event=None):
        return self.is_visible(unit, event)

    def run(self, edit, unit="word", event=None):
        viewer = self.loaded()
        if viewer is None:
            return
        if unit == "page":
            if not viewer.disk_allows("copy text"):
                return
            return viewer.copy_page_text(self.page_read_here(viewer, event))
        if self.said_redrawing(event, "copy" if unit == "image"
                               else "copy text"):
            return
        if unit == "link":
            uri = self._link_under(event)
            if not uri:
                return sublime.status_message("PdfPane: no link there")
            sublime.set_clipboard(uri)
            return sublime.status_message("PdfPane: copied %s" % uri)
        if unit == "note":
            note = self._note_under(event)
            if not note:
                return sublime.status_message("PdfPane: no note there")
            sublime.set_clipboard(note)
            return sublime.status_message(
                "PdfPane: copied the note (%d character%s)"
                % (len(note), "" if len(note) == 1 else "s"))
        if event is None:
            return sublime.status_message(
                "PdfPane: that menu gave no position, so there is nothing "
                "to copy")
        try:
            x, y = self.layout_point(event)
        except Exception as e:
            return V.debug("copy press carried no position: %s" % e)
        if unit == "image":
            # The declined state's dialog is master's, its text ending
            # "Then copy again", and its Reload adds no line of ours
            # (design v4.1 10.3, 10.12; row 8.17).
            if not viewer.disk_allows("copy"):
                return
            return viewer.copy_picture_at(x, y)
        if not viewer.disk_allows("copy text"):
            return
        viewer.copy_unit_at(x, y, unit)


class PdfPaneUndoMarkCommand(PdfPaneBase):
    """ctrl+z in a PdfPane tab: one step back along the tab's ONE ordered
    history (the better undo, design rev 4; Viewer.history_move): his last
    act taken back -- an addition, a removal, a note's edit, a Discard --
    whatever the next save then has to write, or refused with the reason,
    nothing moved. At the start it says so: better than a key that appears
    to do nothing.
    """

    def is_enabled(self):
        """On a keyed tab or its clone, with or without a Viewer
        (unverified-design 5): disabled, the key -- and the Edit menu's
        undo, swapped to this -- did nothing and said nothing on a tab
        whose Viewer is gone or not made yet."""
        return self.viewer() is not None \
            or bool(self.tab().settings().get("pdf_pane_path"))

    def run(self, edit):
        if V.reading_back(self.tab()):
            # None mid-save, mid-read; the key is the one to press again.
            return V.say_reading_back(self.tab(), again="press ctrl+z again")
        self.move(history.UNDO)

    def move(self, direction):
        tab = self.tab()
        V.wake_buffer(tab, "an undo")       # unverified-design C4
        viewer = self.viewer()
        if viewer is None:
            # No Viewer (rows 13w, 13, 13m, 13r, 9a): why, and the tab's
            # own remedy, never silence.
            unknown = V.marks_unknown(tab, None)
            if unknown is not None:
                sublime.status_message(history.unknown_line(unknown,
                                                            direction))
            return
        at = viewer.history.at
        line = viewer.history_move(direction)
        if viewer.history.at != at:
            # Remove's line ("will be removed", "took ... back") is no
            # longer true once its act is undone or redone: down with it,
            # if it is still up.
            viewer.clear_sync_status(viewer.mark_line_gen)
            viewer.drop_false_save_line()
        sublime.status_message(line)


class PdfPaneRedoMarkCommand(PdfPaneUndoMarkCommand):
    """ctrl+y: one step forward along the history (history_move)."""

    def run(self, edit):
        if V.reading_back(self.tab()):
            # None mid-save, mid-read; the key is the one to press again.
            return V.say_reading_back(self.tab(), again="press ctrl+y again")
        self.move(history.REDO)


class PdfPaneDropPendingCommand(PdfPaneBase):
    """Throw away the marks that have not been saved: ONE step (the better
    undo, section 6), its undo brings back what still fits."""

    def is_visible(self):
        viewer = self.viewer()
        return viewer is not None and bool(viewer.pending)

    def is_enabled(self):
        return self.is_visible()

    def description(self, event=None):
        viewer = self.viewer()
        n = len(viewer.pending) if viewer else 0
        return savenet.discard_caption(n)

    def run(self, edit):
        # The buffer's marks, from a clone too, as Revert in a text clone
        # reverts the buffer (call 34).
        if V.reading_back(self.tab()):
            return V.say_reading_back(self.tab())   # none mid-save, mid-read
        viewer = self.viewer()
        if viewer is None or not viewer.pending:
            return
        n = len(viewer.pending)
        # ALWAYS asked, on his instruction 2026-08-28, and he is right: the
        # first version asked only above one mark, on the reasoning that
        # losing one is a re-click. But a menu entry that sometimes stops
        # and sometimes does not is one the reader cannot learn -- the
        # click that discards without asking is the click they did not know
        # they were making. Discard is one step of the history: ctrl+z
        # brings back what still fits the file, ctrl+y discards it again
        # (section 6), and the dialog says so at the moment it matters.
        if not V.pdfpane_modal(
                self.tab().buffer_id(), sublime.ok_cancel_dialog,
                history.discard_dialog(n), "Discard"):
            return              # Cancel, or RETIRED: the new generation's
            #                     Viewer holds the marks now (F2)
        viewer.drop_pending()
        sublime.status_message(history.discard_line(
            n, os.path.basename(viewer.path)))


# What the last right-click was over, per view.
#
# The belt to description()'s braces. A menu caption comes from
# description(), which IS handed the event -- Sublime's own
# open_context_url is written that way, `def description(self, event)` with
# no default -- but only for an entry that has no static "caption", because
# a caption wins. That was the real fault behind "Add a note here" appearing
# over an annotation that had a note: our entries carried captions.
#
# This stays because is_visible() is asked first for the same item and is
# reliably given the event, so a build that hands description() nothing
# still names the right thing rather than the wrong one.
#
# Keyed by view id rather than held on the command, because Sublime's
# command instances are not something to make assumptions about.
_MENU_TARGET = {}


def _lock_reason(viewer, annot, op):
    """A refused row's reason, for its caption (greyed, his decision
    2026-11-26): "" when nothing refuses it."""
    if viewer is None or annot is None:
        return ""
    refused = viewer.refusal(annot, op)
    if not refused:
        return ""
    return (" -- it is read-only" if "read-only" in refused
            else " -- its text is locked" if op == "note"
            else " -- it is locked")


class PdfPaneNoteHereCommand(PdfPaneBase):
    """Right-click: write a note here, or edit the one that is here.

    One command for both, because from the reader's side they are one
    thing: put words on this spot. What is under the pointer decides which
    -- an annotation gets its text changed, bare page gets a new sticky
    note -- and the menu caption says which it will be, so the entry is
    never a surprise.

    The text arrives through an input panel, whose box stays one line high
    (it never grows, measured 2026-09-08): shift+enter puts a line break in
    and the note keeps it, but only one line shows while it is typed, and
    a bigger surface would mean building an editor. `show_input_panel` is
    what Sublime gives, so it is what this uses.
    """

    def want_event(self):
        return True

    def _target(self, event):
        """(viewer, annotation-or-None, page, x_pt, y_pt)."""
        viewer = self.viewer()
        if viewer is None or event is None or viewer.layout is None:
            return None, None, None, None, None
        try:
            x, y = self.layout_point(event)
        except Exception:
            return viewer, None, None, None, None
        hit = viewer.layout.point_pt(x, y, viewer.paper_left())
        if hit is None:
            return viewer, None, None, None, None
        page, x_pt, y_pt = hit
        # A direct dictionary is shown, never edited (M2): over one, the
        # menu offers a new note at the point, not "Edit this note".
        annot = viewer.annot_at(page, x_pt, y_pt)
        if not viewer.changeable(annot):
            annot = None
        return viewer, annot, page, x_pt, y_pt

    def is_visible(self, event=None):
        viewer = self.viewer()
        if viewer is None or not viewer.backend.supports_annotations:
            return False
        target = self._target(event)
        # Remembered for description(), which is called next and may not be
        # given the event -- see _MENU_TARGET.
        if target[2] is not None:
            _MENU_TARGET[("note", self.view.id())] = target
        return target[2] is not None

    def _held(self, event):
        target = self._target(event)
        if target[2] is None:
            target = _MENU_TARGET.get(("note", self.view.id())) or target
        return target

    def is_enabled(self, event=None):
        if not self.is_visible(event):
            return False
        viewer, annot = self._held(event)[:2]
        return not (viewer and viewer.refusal(annot, "note"))

    def description(self, event=None):
        viewer, annot = self._held(event)[:2]
        if annot is None:
            return "Add a note here"
        # text_of, not contents: an edit not yet saved is what the reader
        # last typed, and offering "Add a note" over one is a lie.
        has = bool(viewer.text_of(annot).strip()) if viewer else False
        caption = ("Edit this note" if has
                   else "Add a note to this %s" % annot.kind.lower())
        # Greyed, with the reason (his decision 2026-11-26): a lock in the
        # file refuses it, and the row says which.
        return caption + _lock_reason(viewer, annot, "note")

    def run(self, edit, event=None):
        if V.reading_back(self.tab()):
            return V.say_reading_back(self.tab())   # none mid-save, mid-read
        if self.said_redrawing(event, "add a note", mark=True):
            return
        viewer, annot, page, x_pt, y_pt = self._target(event)
        if viewer is None or page is None:
            return sublime.status_message("PdfPane: that is not on a page")
        refused = viewer.refusal(annot, "note")
        if refused:
            return sublime.status_message(refused)
        window = self.view.window() or sublime.active_window()
        if window is None:
            return
        existing = viewer.text_of(annot) if annot is not None else ""
        # RAW, with its line breaks in it. The input panel's widget takes a
        # real newline -- shift+enter puts one in and it shows as a break,
        # reported from the editor 2026-08-27 -- so a note goes in as it is
        # and comes back as it is.
        #
        # Two worse answers were tried first: collapsing the whitespace for
        # display, which silently rewrote a multi-line note as one line the
        # moment it was edited; and escaping the breaks as \n, which is a
        # notation the reader has to be taught and would have made a literal
        # backslash-n impossible to type.
        caption = ("Note (shift+enter for a line break):" if annot is None
                   else "Note on this %s (shift+enter for a line break):"
                        % annot.kind.lower())

        handle = getattr(self.view, "buffer", None)
        buffer = handle() if handle is not None else None
        # The PDF's full path, captured now: a closed view's settings are
        # not read later (a reopen's new tab is found by it, §1.3).
        full = self.tab().settings().get("pdf_pane_path") or ""
        name = os.path.basename(full)
        # What the panel is open on, kept by the Viewer so that a flush
        # writing that mark rebases it (M10, K5): its identity, the record
        # the file was read as (a saved mark's; a pending one has none yet),
        # and its contents now. One per window, as the panel is. Opened on a
        # mark PdfPane wrote and has not read back, it carries that write's
        # read number and the text it sent: a change Enter finds may be
        # PdfPane's own.
        written = viewer.written_unread.get(V.identity(annot))
        panel = V.NotePanel(V.identity(annot),
                            annot if annot is not None and annot.obj
                            else None,
                            annot.contents if annot is not None else None,
                            written[0] if written else None,
                            written[1] if written else None)
        viewer.open_panels[window.id()] = panel

        def done(typed):
            # .strip() only: the breaks INSIDE are the note's own.
            text = typed.strip()
            if annot is None and not text:
                return              # an empty new note is not a note
            # The commit runs in a task of its own, after run() returned
            # (the third attack's #5), so it asks again what run() asked --
            # its Viewer first, found at commit time (C8): the tab may have
            # closed meanwhile, handing the document to its clone, and the
            # captured Viewer is closed then. A refusal that can be pressed
            # again gives back what he TYPED, not the file's text (his
            # decision, 2026-10-24), at the next tick: the panel's own
            # on_done is still running. One that cannot -- no tab, the mark
            # gone -- reopens nothing, and the text goes to the console.
            keyed = self._keyed_now(buffer, full)
            if keyed is not None:
                # An asleep tab wakes first (unverified-design C4): its
                # Viewer would never land otherwise, and row 1 would hold.
                V.wake_buffer(keyed, "a note")
            now = V.viewer_of(keyed) if keyed is not None else None
            if keyed is None:
                # No tab of the document is left (part B, C8's none case):
                # a panel reopened here could never land.
                print("PdfPane: the note for %s was not written -- your "
                      "text: %s" % (name, json.dumps(text)))
                return sublime.status_message(
                    "PdfPane: %s is no longer open -- your note text is in "
                    "the console" % name)
            if V.reading_back(keyed):
                # X: a save's gap, or its read-back (14.23.4).
                V.say_reading_back(keyed, "press Enter again")
                return sublime.set_timeout(
                    lambda: ask(keyed.window() or window, typed), 0)
            # The marks not known now (unverified-design 1, 3): no Viewer
            # or no layout holds EVERY commit, a new note's too (its
            # note_at before the landing lost the carried marks, 88008);
            # an edit resolve cannot find says why, never "removed or
            # hidden". A mark resolve finds goes on (a pending addition).
            unknown = V.marks_unknown(keyed, now)
            if unknown is not None and (
                    now is None or now.layout is None
                    or (annot is not None
                        and now.resolve(panel.key) is None)):
                line = history.unknown_line(unknown, history.NOTE)
                if unknown.held:
                    sublime.status_message(line)
                    return sublime.set_timeout(
                        lambda: ask(keyed.window() or window, typed), 0)
                print("%s -- your text: %s" % (unknown.fact,
                                               json.dumps(text)))
                return sublime.status_message(line)
            if annot is None:
                now.note_at(page, x_pt, y_pt, text)
                return sublime.status_message(
                    "PdfPane: note added -- ctrl+s to keep it")
            # The mark, by its identity now (M10): its serial while pending,
            # else the record it was booked as when written; its number in
            # the file. Not found -- removed, undone, orphaned, hidden, or
            # marked for removal (K8) -- there is nothing to edit. Found,
            # it is the same note when its kind, place and colour are the
            # base's (same_mark): the record the panel opened on, or for an
            # addition the record it was booked as. Else another program
            # moved or recoloured it, or put a different mark under its
            # number.
            mark = now.resolve(panel.key)
            base = panel.record
            if base is None and panel.key and panel.key[0] == "serial":
                base = now.booked.get(panel.key[1])
            if mark is not None and base is not None \
                    and not V.same_mark(base, mark):
                print("PdfPane: that note was moved, recoloured or replaced "
                      "by another program -- your text: %s"
                      % json.dumps(text))
                return sublime.status_message(
                    "PdfPane: that note was moved, recoloured or replaced "
                    "by another program -- your text is in the console")
            if mark is None:
                # Removed (by anyone, or marked for removal) or hidden --
                # resolve cannot tell which, so the line names both.
                print("PdfPane: that note was removed or hidden -- your "
                      "text: %s" % json.dumps(text))
                return sublime.status_message(
                    "PdfPane: that note was removed or hidden -- your text "
                    "is in the console")
            if not V.unchanged(base, mark, panel.contents):
                # The note's text, author or date is not what the panel's
                # base says: an edit of this note, or another note given
                # its number (a twin, rows 1581, 1583) -- PdfPane cannot
                # tell, so it says both. Another program's: nothing is
                # written, Enter or not (his decision 2026-11-26, "never
                # offer to overwrite"); his text goes to the console and he
                # opens the note again. After PdfPane's own unconfirmed
                # write, a change that write could have made may be its
                # own: his text is offered over what is there (his "keep
                # asking"), once.
                reads = "it now reads: %s%s" % (
                    json.dumps(mark.contents),
                    " (author: %s)" % json.dumps(mark.author)
                    if mark.author else "")
                if panel.own_unconfirmed is not None \
                        and V.own_write_could_explain(
                            base, mark, panel.contents, panel.own_sent):
                    print("PdfPane: %s's note was changed or replaced (%s) "
                          "-- %s" % (name, V.ORPHAN_CAUSES["unsure"], reads))
                    if mark.obj:
                        panel.record = mark
                    panel.contents = mark.contents
                    panel.own_unconfirmed = None
                    sublime.status_message(
                        "PdfPane: that note was changed or replaced, maybe "
                        "by PdfPane's own earlier save -- enter writes your "
                        "text over it, esc keeps it")
                    return sublime.set_timeout(
                        lambda: ask(keyed.window() or window, typed), 0)
                print("PdfPane: %s's note was changed or replaced by another "
                      "program -- %s -- your text: %s"
                      % (name, reads, json.dumps(text)))
                return sublime.status_message(
                    "PdfPane: that note was changed or replaced by another "
                    "program -- your text is in the console")
            if not text and not now.text_of(mark).strip():
                return              # nothing was there, nothing was typed
            did = now.note_annotation(mark, text)
            if did == "locked":
                # A lock another program set since the panel opened.
                refused = now.refusal(mark, "note")
                said = refused.split(" -- ")[0]
                print("%s -- your text: %s" % (said, json.dumps(text)))
                return sublime.status_message(
                    "%s -- your text is in the console" % said)
            if did == "unchanged":
                # Opening the prompt and pressing enter is not an edit,
                # and saying nothing at all about it would look like the
                # command failing.
                return sublime.status_message(
                    "PdfPane: the note is unchanged")
            if did == "reverted":
                return sublime.status_message(
                    "PdfPane: the note is back to what is saved -- nothing "
                    "left to write")
            sublime.status_message(
                "PdfPane: note %s -- ctrl+s to keep it"
                % ("cleared" if not text else "written"))

        def ask(window, initial):
            # keep_text: should PdfPane reload while it is open, what he
            # typed goes to the console, not nowhere (G-3''), unless it is
            # the note's saved text (its record's, at the open; nothing for
            # a new note).
            widget = sublime.show_input_panel(
                window, caption, initial, done, None, None, keep_text=True,
                baseline=panel.contents or "")
            # The caret at the end of the text, nothing selected, as every
            # other note editor does: a selected body is a trap -- the reader
            # right-clicks meaning to add a sentence, types one character,
            # and the body the README advertises as multi-line is gone, with
            # enter committing it. The panel opens that way by itself on 4215
            # (V.select_panel_text); this holds it wherever it does not, as
            # was reported from the editor 2026-08-28. The same for the text
            # a refused commit gives back.
            if initial:
                try:
                    widget.sel().clear()
                    widget.sel().add(sublime.Region(widget.size()))
                except Exception:
                    pass            # a widget is a view, but not our view

        ask(window, existing)

    def _keyed_now(self, buffer, full=None):
        """The view a note's commit writes into: the tab it was opened in,
        while that is open; else a view of its buffer that carries the
        keys now -- the heir a closed original handed them to (C8); else
        the tab of the same PDF, `full` (its path, captured when the panel
        opened) -- the tab a reopen made (the tool map's §1.3: the mark's
        serial and number ride in the carried mirror). Open is live(), never
        is_valid(), which 4213 answers True for a closed view (R17). None
        when no tab of it is left."""
        views = [self.view] + (buffer.views() if buffer is not None else [])
        for view in views:
            if V.live(view) and view.settings().get("pdf_pane_path"):
                return view
        if full:
            return V.find_view(None, full)
        return None


class PdfPaneRemoveHereCommand(PdfPaneBase):
    """Right-click an annotation, choose this, and it goes on the next save.

    Only annotations already in the file: an unsaved one is taken back with
    ctrl+z (ctrl+y puts it back) or with "Discard unsaved changes" (ctrl+z
    brings back what still fits the document), neither of which touches
    the document.
    """

    def want_event(self):
        return True

    def _annot_under(self, event):
        viewer = self.viewer()
        if viewer is None or event is None or viewer.layout is None:
            return None, None
        try:
            x, y = self.layout_point(event)
        except Exception:
            return viewer, None
        hit = viewer.layout.point_pt(x, y, viewer.paper_left())
        if hit is None:
            return viewer, None
        return viewer, viewer.annot_at(hit[0], hit[1], hit[2])

    def is_visible(self, event=None):
        viewer = self.viewer()
        if viewer is None or not viewer.backend.supports_annotations:
            return False
        found = self._annot_under(event)
        # Never over a direct dictionary, which has no object of its own
        # to remove (M2).
        if found[1] is not None and viewer.changeable(found[1]):
            _MENU_TARGET[("remove", self.view.id())] = found
            return True
        return False

    def _held(self, event):
        found = self._annot_under(event)
        if found[1] is None:
            found = _MENU_TARGET.get(("remove", self.view.id())) or found
        return found

    def is_enabled(self, event=None):
        if not self.is_visible(event):
            return False
        viewer, annot = self._held(event)
        return not (viewer and viewer.refusal(annot, "remove"))

    def description(self, event=None):
        viewer, annot = self._held(event)
        return ("Remove this %s"
                % (annot.kind.lower() if annot else "annotation")
                + _lock_reason(viewer, annot, "remove"))

    def run(self, edit, event=None):
        if V.reading_back(self.tab()):
            return V.say_reading_back(self.tab())   # none mid-save, mid-read
        if self.said_redrawing(event, "remove a mark", mark=True):
            return
        viewer, annot = self._annot_under(event)
        if viewer is None or not viewer.changeable(annot):
            return sublime.status_message(
                "PdfPane: there is no annotation there that can be removed")
        refused = viewer.refusal(annot, "remove")
        if refused:
            return sublime.status_message(refused)
        viewer.remove_annotation(annot)


class PdfPaneSourceHereCommand(PdfPaneBase):
    """Right-click a line, choose this, and its source opens.

    The discoverable half of inverse search, and the reason the arming
    machine could go. A menu invocation carries the press's coordinates --
    measured 2026-08-26, `{'modifier_keys': {}, 'text_point': 104,
    'x': 563.5, 'y': 333.5}`, cross-checked against `Layout` and against
    `text_point`, which named the same page -- so an item can act on the
    line that was right-clicked rather than on the page.

    It needs no anchor, which is the whole point: a right-click reaches
    Sublime over a phantom where a left click does not, so the page can stay
    paper and this still works on every pixel of it.

    A menu entry has no context key. `is_visible()` is its only gate, and an
    entry that leaked into every right-click in the editor would be worse
    than the binding it replaces.
    """

    def want_event(self):
        return True

    def is_visible(self, event=None):
        viewer = self.viewer()
        if viewer is None or not viewer.sync_usable():
            return False
        # A LINE, not merely a page. The entry says "this line" and the
        # refusal behind it says "no text there -- inverse search needs a
        # line", so offering it over blank paper was the entry promising
        # something its own error message knew it could not do.
        #
        # The snap is the same one `inverse_search_at` applies to the press
        # itself -- `pdftext.span_at`, through `text_near` -- so the entry
        # appears exactly where a press would find a line, gaps between
        # rows included, and nowhere else.
        return self.text_under(event) is not False

    def is_enabled(self, event=None):
        return self.is_visible(event)

    def description(self, event=None):
        return "Open the source of this line"

    def run(self, edit, event=None):
        if self.said_redrawing(event, "open the source"):
            return
        viewer = self.loaded()
        if viewer is None:
            return
        if event is None:
            return viewer.place(self.view)._set_sync_status(NO_POSITION)
        try:
            x, y = self.layout_point(event)
        except Exception as e:
            return V.debug("menu press carried no usable position (%r): %s"
                           % (event, e))
        viewer.click(x, y, event.get("modifier_keys"), 2, action="source")


class PdfPaneClickTestCommand(PdfPaneBase):
    """Draw one clickable band on the page and report whether it fires.

    The one measurement that has never been made inside a PdfPane tab: every
    hotspot probe so far has run in the self-check's scratch view.
    """

    def run(self, edit, on_a_line=False, crowd=False):
        if self.only_in_the_tab():
            return
        viewer = self.loaded()
        if viewer:
            viewer.click_test(on_a_line=on_a_line, crowd=crowd)


class PdfPaneSynctexStatusCommand(sublime_plugin.WindowCommand):
    """Why SyncTeX is or is not working here, with the raw output.

    Written because "forward search does nothing" has half a dozen causes
    that all look identical from the outside: no binary, no .synctex.gz
    because the build does not pass -synctex=1, a PDF that is not the one
    this .tex builds, a stale sidecar, a path that cannot cross the WSL
    boundary. The status bar can only say one of them, quietly, after the
    fact. This says all of them, in a tab, with the command it ran.
    """

    def run(self):
        view = self.window.active_view()
        if view is None:
            return
        # A diagnostic of the tab's own Viewer and view (design 2.6a).
        tab = V.live_keyed(view)
        if tab is not None and tab.id() != view.id():
            return sublime.status_message(
                "PdfPane: run this in the PDF's own tab")
        threading.Thread(target=self._collect, args=(view,),
                         daemon=True).start()

    def _collect(self, view):
        out = []

        def say(line=""):
            out.append(line)

        say("PdfPane: SyncTeX status")
        say("=" * 60)
        say("")
        settings = V.settings()
        say("Settings")
        keys = ("synctex", "synctex_path")
        if sys.platform == "win32":
            keys += ("wsl_synctex_paths",)
        for key in keys:
            say("  %-18s %r" % (key, settings.get(key)))
        say("")

        # The PDF this is about, whose location's synctex runs (the tool
        # map: a SyncTeX's location is its PDF's).
        subject = self._subject(view)
        state, spec, reason = V.synctex_probe(subject)
        say("The binary")
        for line in V.synctex_binary_lines(
                V.location_of(subject) if subject else V.all_locations()[0]):
            say(line)
        say("")

        path = view.file_name() or ""
        viewer = V.for_view(view)
        pdf = None
        if viewer is not None:
            pdf = viewer.path
            say("This tab is a PdfPane view of")
            say("  %s" % pdf)
            say("  pages          %s" % viewer.n_pages())
            say("  index          %s" % viewer.index_state)
            say("  line boxes     %d page(s), %d span(s)"
                % (len(viewer.line_boxes),
                   sum(len(b) // 4 for b in viewer.line_boxes.values())))
            # The tab itself, because every hotspot measurement so far was
            # made in a scratch view and the differences live here.
            say("  file_name()    %s" % (view.file_name() or "None"))
            say("  read only      %s   scratch %s"
                % (view.is_read_only(), view.is_scratch()))
            say("  phantoms       %d in the set"
                % len(viewer.page_record() or ()))
            for phantom in (viewer.page_record() or ())[:1]:
                say("  on_navigate    %r" % (phantom.on_navigate,))
            # Usable only when the probe this tab ran found synctex: never
            # "ready" under its own NOT FOUND, FAILED or refusal line (the
            # rig's tool-trouble run, 9a).
            usable = viewer.sync_usable() and state == "present"
            say("  usable here    %s" % usable)
            # What is actually in the phantoms on screen, rather than what
            # the code thinks it would build. The two came apart once
            # already: a page memoised before the index arrived kept a
            # target-free phantom, and every click on it did nothing.
            first, last = viewer.tab_place.visible
            for page in range(first, last + 1):
                html = viewer._html.get(page)
                if html is None:
                    continue
                # The spans are what a press is RESOLVED against, not what
                # is drawn: the page draws anchors only for the document's
                # own links and the focus strip. A page with many spans and
                # two anchors is healthy.
                spans = len(viewer.line_boxes.get(page, ())) // 4
                # A link over a line is no longer a worry about which was
                # emitted last -- both anchors carry the same href and the
                # point decides -- but how much of the page the document's
                # own links cover is still worth saying.
                links = viewer.links_by_page.get(page) or []
                box = viewer.layout.boxes[page]
                area = sum(abs((b[2] - b[0]) * (b[3] - b[1]))
                           for b in (l.box for l in links))
                page_area = box.w_pt * box.h_pt or 1.0
                say("  page %-4d      %d anchor(s) on screen, %d span(s) "
                    "known, %d link(s) covering %.1f%% of the page%s"
                    % (page + 1,
                       html.count('<a href="%s"' % V.CLICK_HREF),
                       spans, len(links), 100.0 * area / page_area,
                       viewer.sheet_note(page)))
            if not usable:
                say("    because: %s" % status.why_not(viewer, settings))
            elif viewer.index_state == "complete" and viewer.line_boxes:
                say("")
                say("  Inverse search is ready: RIGHT-CLICK a line of")
                say("  text and choose \"Open the source of this line\".")
                say("  It resolves to the nearest line of text, so blank")
                say("  paper, margins and figures do nothing.")
                say("  (Example.sublime-mousemap has ctrl+right-click for")
                say("  the same thing in one step.)")
            elif viewer.index_state in ("building", "absent", "failed"):
                # It answers per page, on the pages with line boxes, which
                # is what N counts: after a Save As (C-11) all of them, after
                # a failed reload none, while building the chunks read (A10).
                say("    the text index is %s -- inverse search answers on "
                    "%d of %d pages now" % (viewer.index_state,
                                            len(viewer.line_boxes),
                                            viewer.n_pages()))
        elif path.lower().endswith((".tex", ".ltx", ".latex", ".rnw",
                                    ".dtx")):
            say("This tab is a LaTeX source file")
            say("  %s" % path)
            head = view.substr(sublime.Region(0, min(view.size(), 4096)))
            root, out_dir = V.synctex.resolve_magic(path, head)
            say("  %%!TEX root              %s" % (root or "(none declared)"))
            say("  %%!TEX output_directory  %s" % (out_dir or "(none)"))
            override = view.settings().get("pdf_pane_pdf")
            anchor = findpdf.anchor_of(view, override)
            say("  pdf_pane_pdf            %s%s" % (
                override or "(unset)",
                "   (taken from the project file's folder, %s)" % anchor
                if anchor else ""))
            say("")
            say("  PDFs it could build to, best first:")
            for candidate in V.synctex.pdf_candidates(path, root, out_dir,
                                                      override,
                                                      anchor=anchor):
                say("    %s   %s" % ("EXISTS " if os.path.isfile(candidate)
                                     else "missing", candidate))
            # Rule P on a full look of its own (findpdf, section 11): what
            # forward search uses, what was chosen in PdfPane, and the
            # builds nearby that list this file.
            facts = findpdf.capture(view, anchor=anchor)
            look = findpdf.run_look(facts)
            res = findpdf.decide(facts, look)
            pdf = res.target if res.kind == findpdf.TARGET else None
            say("")
            if pdf:
                say("  chosen: %s" % pdf)
                say("  decided by: %s" % _TIER_WORDS.get(res.tier,
                                                         res.tier))
            elif res.kind == findpdf.CHOOSE:
                say("  chosen: NONE -- forward search opens the list (%s)"
                    % (res.reason or "no build nearby lists it"))
            else:
                say("  chosen: NONE -- %s" % (_line_of(res, facts) or "")
                    .replace("PdfPane: ", ""))
            record = findpdf.record_of(facts.key)
            if record is not None:
                check = look.record_check
                used = res.record is not None and res.target == record["pdf"]
                if used:
                    how = "used"
                elif check is not None and not check.valid:
                    how = "not used: %s" % check.reason
                else:
                    how = "not used: %s decides" % _TIER_WORDS.get(
                        res.tier, "another rule")
                say("  chosen in PdfPane: %s (%s)" % (record["pdf"], how))
            listing = [b for b in look.builds if b.lists]
            say("  builds nearby that list it: %s" % (
                "none" if not listing else ""))
            for build in listing:
                say("    %s%s" % (build.pdf, "   (built from %s, which is "
                                  "gone)" % build.main if build.orphan
                                  else ""))
        else:
            say("This tab is neither a PDF nor a .tex, so there is nothing")
            say("to check. Open one and run this again.")

        if pdf:
            say("")
            say("The SyncTeX data")
            sidecars = V.synctex.sidecars(pdf)
            if not sidecars:
                base = os.path.splitext(os.path.basename(pdf))[0]
                say("  NONE. Neither %s.synctex.gz nor %s.synctex exists "
                    "beside the PDF." % (base, base))
                say("")
                say("  This is the commonest cause of \"nothing happens\":")
                say("  the PDF was built without -synctex=1, so there is no")
                say("  correspondence to look anything up in. Add the flag to")
                say("  your build -- pdflatex -synctex=1, or latexmk with")
                say("  -synctex=1 -- rebuild, and try again.")
            else:
                for name in sidecars:
                    say("  %s   %d bytes" % (name, os.path.getsize(name)))
                # Rule R's verdict (V.sync_verdict), on this thread: the
                # open tab's, found by the one-document rule, for the build
                # on its screen; else from the files, against our own
                # save's record of the file -- also with the PDF closed
                # (OS-2).
                stale, said, sure = V.sync_verdict(pdf, viewer)
                if said:
                    say("  %s" % V.synctex.stale_words(
                        V.synctex.STATUS, stale, said, sure))

        if pdf and spec is not None and path.lower().endswith(
                (".tex", ".ltx", ".latex", ".rnw", ".dtx")):
            say("")
            say("A real forward-search query, and what it answered")
            line = view.rowcol(view.sel()[0].end())[0] + 1 if len(view.sel()) \
                else 1
            try:
                argument = V.synctex.view_argument(
                    line, 1, V.to_tool(spec, os.path.normpath(
                        os.path.abspath(path)), pdf))
                target = V.to_tool(spec, pdf)
                say("  $ synctex view -i %s -o %s" % (argument, target))
                raw, error = V.run_synctex(spec, ["view", "-i", argument,
                                                  "-o", target])
                say("")
                if error:
                    # A failed run (v3.15, L1): its reason, not its output.
                    detail = getattr(error, "detail", "")
                    say("  FAILED: %s%s" % (error, " (%s)" % detail
                                           if detail else ""))
                else:
                    for record_line in (raw or "(no output)").splitlines():
                        say("  | %s" % record_line)
                    records = V.synctex.parse_view(raw or "")
                    say("")
                    say("  parsed: %d record(s)%s"
                        % (len(records),
                           "" if records else " -- so nothing to scroll to"))
                    for record in records:
                        say("    %r" % (record,))
                    untagged = V.synctex.no_tag(raw or "")
                    if untagged:
                        say("  synctex does not know this file: %s"
                            % untagged)
                        say("  (it is not part of the document this PDF "
                            "was built from)")
            except Exception as e:
                say("  the query itself failed: %s: %s"
                    % (type(e).__name__, e))

        say("")
        text = "\n".join(out)
        print(text)
        sublime.set_timeout(lambda: self._show(text), 0)

    @staticmethod
    def _subject(view):
        """The PDF SyncTeX status is about: the tab's own, or the one a
        .tex builds to (as its section below finds it), or None."""
        viewer = V.for_view(view)
        if viewer is not None:
            return viewer.path
        path = view.file_name() or ""
        if not path.lower().endswith((".tex", ".ltx", ".latex", ".rnw",
                                      ".dtx")):
            return None
        facts = findpdf.capture(view, anchor=findpdf.anchor_of(
            view, view.settings().get("pdf_pane_pdf")))
        res = findpdf.decide(facts, findpdf.last_look(facts.key))
        return res.target if res.kind == findpdf.TARGET else None

    def _show(self, text):
        view = self.window.new_file()
        view.set_name("PdfPane SyncTeX status")
        view.set_scratch(True)
        view.settings().set("word_wrap", False)
        view.run_command("append", {"characters": text})


def _input_panel_up(window):
    """Is an input panel up in `window` -- PdfPane's note, password, Go to
    page, Export or find prompt, or another package's? Showing an output
    panel over one closes it through its on_cancel, losing what was typed
    (measured, pwfocus rig 2026-10-31), so Status and Report a bug wait for
    it (design status-report rev 3.1, 1.4). The value PdfPane already reads
    for one (_our_prompt_focused, the password prompt's ask)."""
    return window is not None and window.active_panel() == "input"


def _wait_for_prompt(caption):
    """What `PdfPane: <caption>` says while an input panel is up. No Enter:
    in PdfPane's find prompt Enter steps, and Escape closes every input
    panel."""
    return ("PdfPane: %s would close the input box that is open -- finish "
            "it, or close it with Escape, then run PdfPane: %s again"
            % (caption, caption))


class PdfPaneStatusCommand(sublime_plugin.WindowCommand):
    """PdfPane: Status -- what PdfPane knows now, in the bottom panel
    (core/status.py; design status-report rev 3.1, 1). Instant: it reads
    memory and writes the panel once; a second run rewrites it. Shown
    without the focus, so the keys stay in the file."""

    def run(self):
        if _input_panel_up(self.window):
            return sublime.status_message(_wait_for_prompt("Status"))
        window = self.window
        text = "\n".join(status.status_lines(window,
                                             status.subject_of(window)))
        # Found before it is made: a second create_output_panel empties a
        # panel (Find All rig R2).
        panel = window.find_output_panel(status.PANEL) \
            or window.create_output_panel(status.PANEL)
        settings = panel.settings()
        for key in ("gutter", "line_numbers", "word_wrap",
                    "scroll_past_end"):
            settings.set(key, False)
        panel.set_read_only(False)
        try:
            panel.run_command("pdf_pane_replace", {"text": text})
        finally:
            panel.set_read_only(True)
        panel.clear_undo_stack()
        window.run_command("show_panel", {"panel": "output." + status.PANEL})


class PdfPaneReportBugCommand(sublime_plugin.WindowCommand):
    """PdfPane: Report a bug -- Status and what an issue needs, in a new
    tab to read and paste (core/status.py; design status-report rev 3.1,
    2). Everything is computed before the tab is made, and written once;
    PdfPane never changes it afterwards. It starts as a scratch tab, so a
    close asks nothing, and becomes a normal one at his first edit, so a
    close after typing asks Sublime's Save Changes box (_report_typed_in;
    N1, settled by the coordinator)."""

    def run(self):
        if _input_panel_up(self.window):
            return sublime.status_message(_wait_for_prompt("Report a bug"))
        window = self.window
        text, slot = status.report_text(window, status.subject_of(window))
        view = window.new_file()
        view.set_name("PdfPane bug report")
        view.set_scratch(True)
        markdown = "Packages/Markdown/Markdown.sublime-syntax"
        if markdown in sublime.find_resources("Markdown.sublime-syntax"):
            view.assign_syntax(markdown)
        view.settings().set("word_wrap", False)
        view.run_command("append", {"characters": text})
        view.settings().set(status.REPORT_WRITTEN, view.change_count())
        view.sel().clear()
        view.sel().add(sublime.Region(slot))
        view.show(slot)


def _report_typed_in(view):
    """A Report tab edited after PdfPane's own write becomes a normal tab,
    so closing it asks Sublime's Save Changes box: his description is not
    lost to a ctrl+w (N1, settled by the coordinator). Once; any other view
    is left alone."""
    written = view.settings().get(status.REPORT_WRITTEN)
    if written is None or view.change_count() <= written:
        return
    view.settings().erase(status.REPORT_WRITTEN)
    view.set_scratch(False)


class PdfPaneReloadCommand(PdfPaneBase):
    """Also on a keyed tab with no Viewer -- a load that failed and kept
    the tab: there it attaches again. From a clone, the tab's: the buffer's
    document."""

    def is_enabled(self):
        return (self.viewer() is not None
                or bool(self.tab().settings().get("pdf_pane_path")))

    def run(self, edit):
        if self.viewer() is None:
            tab = self.tab()
            if _locked_now(tab):
                # T3 (pwfocus): a locked tab is asked, not reloaded (F11);
                # its lines are the ask's own (A2-3). Where he acted: a
                # clone's window shows the tab's prompt (2.6c).
                return _explicit(self.view)
            path = tab.settings().get("pdf_pane_path")
            if path:
                sublime.status_message("PdfPane: opening %s again"
                                       % os.path.basename(path))
                V.reopen(tab)
            return
        viewer = self.loaded()
        if viewer:
            viewer.reload()
            # Keyed, on the view he pressed in, so the answer takes it
            # down (Viewer._reloaded): a status message outlived a fast
            # reload by Sublime's 4-5 s. After reload(): its _drop_text
            # empties the sync key.
            viewer.place(self.view)._set_sync_status("PdfPane: reloading")
            viewer.reload_line_gen = viewer.sync_status_gen


class PdfPanePressCommand(sublime_plugin.TextCommand):
    """A press in a PdfPane page view: the package's mousemap binds every
    press Sublime's own Default mousemap gives to drag_select on that
    platform (build 4215's entries, with their buttons, counts, modifiers
    and arguments) to this, in the page syntax's scope only (`selector`
    `text.pdfpane - text.pdfpane.matches`: Find All's list keeps its own
    clicks), so Sublime's own drag_select never runs there; presses Default
    gives to other commands (menus, Linux's middle-button paste) stay
    Sublime's. It focuses the view pressed and does nothing else -- no
    caret, no scroll; a drag does nothing either (his question 2026-11-20: "can we block clicks in the
    buffer? That would make the move impossible"). Inline, the text area
    right of the paper is the page's page-tall line, and drag_select there
    moved the caret and jumped the view up to the line's top (rig RI-C4);
    with the plain press and its double bound to this nothing moves and the
    tab still takes focus (rig 'Block the press (6981c91)', arm B2f, 4213
    and 4215; a .tex view under the same mousemap unaffected; the other
    presses unmeasured). A press on a page's phantom is minihtml's, and
    takes no focus, as before.

    Anywhere else -- reachable only where Sublime ignores a mousemap's
    context (before build 4151, below PdfPane's minimum) -- it runs
    Sublime's own drag_select with the same press and its arguments, so a
    click there still does what it always did (unmeasured: the
    forwarding)."""

    def want_event(self):
        return True

    def run(self, edit, event=None, **press):
        view = self.view
        if V.viewer_of(view) is None \
                and not view.settings().get("pdf_pane_view"):
            args = dict(press)
            if event is not None:
                args["event"] = event
            view.run_command("drag_select", args)
            return
        window = view.window()
        if window is not None:
            window.focus_view(view)


# The page appearance (hue design rev3). Global, like Preferences'
# color_scheme: the selector is "UI: Select Color Scheme" for the pages.
# Measured on 4213 and 4215 (hue/selector/): a ListInputHandler gets
# preview(v) for the pre-selected row as the list opens and for every row
# highlighted after (by key, or by a filter that moves it), at once;
# Escape calls cancel() and nothing else; Enter calls validate, confirm,
# then run(v). Sublime's own selector debounces its preview by 250 ms in a
# timer that a cancel does not stop -- Down then Escape within it leaves
# the hovered scheme in force (measured). This one has no timer (his rule,
# test_wiring's TestNoNewTimers): a preview is drawn at the highlight, on
# the tabs in sight only, each keeping its pages up until the new look
# lands, and a later highlight's render supersedes an earlier one's.
_CURRENT_KIND = (getattr(sublime, "KIND_ID_COLOR_GREENISH", 4), "\u2713",
                 "Current")
APPEARANCE_ROWS = {
    R.ORIGINAL: ("Original", "the page as its author made it"),
    R.SCHEME: ("Scheme", "paper and ink of your colour scheme; every page "
                         "on the scheme's paper"),
    R.READABLE: ("Readable", "paper and ink of your colour scheme; a page "
                             "takes the other side where it reads better"),
    R.INVERT: ("Invert", "every colour inverted, as most PDF readers do"),
    R.AUTO: ("Auto", "Readable while the colour scheme is dark, Original "
                     "on a light one"),
}


class AppearanceInputHandler(sublime_plugin.ListInputHandler):

    def name(self):
        return "appearance"

    def placeholder(self):
        return "Page appearance"

    def list_items(self):
        current = V.chosen_appearance()
        items = [sublime.ListInputItem(
            APPEARANCE_ROWS[value][0], value,
            details=APPEARANCE_ROWS[value][1],
            kind=_CURRENT_KIND if value == current else sublime.KIND_AMBIGUOUS)
            for value in R.APPEARANCES]
        return items, R.APPEARANCES.index(current)

    def preview(self, value):
        if not sublime.retired:
            V.preview_appearance(value)

    def cancel(self):
        if not sublime.retired:
            V.preview_appearance(None)

    def confirm(self, value):
        V._confirmed[0] = value         # Sublime activates the view next


def _judged_on(window):
    """(style, backend) to say what "auto" draws in `window`: a PDF tab in
    sight there (V.in_sight), else the window's own scheme with a MuPDF
    backend, the one that draws every value; None outside a window."""
    if window is None:
        return None, None
    for viewer in list(V.VIEWERS.values()):
        if viewer.layout is None:
            continue
        for view in V.buffer_views(viewer.view):
            if view.window() is not None and view.window().id() == window.id() \
                    and V.in_sight(view):
                return viewer.style_used or viewer._tab_style(), viewer.backend
    view = window.active_view()
    if view is None:
        return None, None
    return view.style(), _DRAWS_EVERY_VALUE


class _DrawsEveryValue:
    supports_tint = supports_invert = True


_DRAWS_EVERY_VALUE = _DrawsEveryValue()


def _say_appearance(value, window, unsaved=None):
    """The bar's one line for a choice: the value, what auto draws here,
    why the backend cannot draw it, and LAST why it was not saved (the bar
    holds one message: hue rev4, UI A1)."""
    style, backend = _judged_on(window)
    drawn, why = (V.resolve_for(value, style, backend)
                  if backend is not None else (value, None))
    line = "PdfPane: page appearance: %s" % APPEARANCE_ROWS[value][0]
    if why:
        line += " -- %s" % why
    elif value == R.AUTO and drawn != R.AUTO:
        line += " (%s here)" % APPEARANCE_ROWS[drawn][0]
    if unsaved:
        line += " -- %s" % unsaved
    sublime.status_message(line)


def _choose(value, window):
    done, words = V.choose_appearance(value)
    if done:
        _say_appearance(value, window, words)
    else:
        sublime.status_message("PdfPane: %s" % words)


class PdfPaneSelectAppearanceCommand(sublime_plugin.WindowCommand):
    """PdfPane: Select Page Appearance -- the palette's list, with a
    preview. Key bindings use pdf_pane_page_appearance."""

    def run(self, appearance):
        if sublime.retired:
            sublime.say_late()
            return
        _choose(appearance, self.window)

    def input(self, args):
        if "appearance" not in args:
            return AppearanceInputHandler()
        return None


class PdfPanePageAppearanceCommand(sublime_plugin.WindowCommand):
    """For key bindings (no palette row; his decision 2026-11-28, hue
    rev4), with no memory: {"appearance": v} sets v; {"cycle": [v, ...]} steps to the
    value after the setting in the list (its first when the setting is not
    in it); with no argument original <-> scheme."""

    def run(self, appearance=None, cycle=None):
        if sublime.retired:
            sublime.say_late()
            return
        if appearance is not None:
            _choose(appearance, self.window)
            return
        value = V.next_appearance(cycle)
        if value is None:
            sublime.status_message(
                "PdfPane: a cycle is a list of %s" % ", ".join(R.APPEARANCES))
            return
        _choose(value, self.window)


class PdfPaneOutlineCommand(PdfPaneBase):
    """The document's own table of contents, in the quick panel.

    Read once at load and kept on the Viewer, like the links and the
    annotations: this used to spawn a thread and a `mutool run` on every
    invocation, and pass no password, so an encrypted document's outline
    simply failed.

    A quick panel rather than a pane, and that was decided rather than
    defaulted to. A pane costs a full re-rasterise of the document, because
    pages are laid out to the viewport width; a phantom inside the buffer is
    worse, because it would sit in the rows the viewer reads the chrome
    from (`_adopt_geometry`; `Layout.calibrate()` divided what it could not
    account for across every page) and be absorbed silently. The
    quick panel is filterable by typing, which neither of those is, and the
    thing it cannot do -- say where you are while you read -- is the status
    line's job and is done there.
    """

    def run(self, edit):
        viewer = self.loaded()
        if not viewer:
            return
        window = self.view.window()
        if viewer.outline_state == "ready":
            return self._show(window, viewer)
        if _outline_unavailable(viewer):
            return sublime.status_message(outline_sentence(viewer))
        # Still in flight, or never asked for -- which happens for a tab
        # restored before the worker ran. Ask, and come back.
        viewer.start_outline()
        sublime.status_message("PdfPane: reading the outline...")
        self._wait(window, viewer, tries=40)

    def _wait(self, window, viewer, tries):
        place = viewer.place(self.view)
        if place is None or not place.live():
            return
        if viewer.outline_state == "ready":
            return self._show(window, viewer)
        if _outline_unavailable(viewer):
            # Turned "failed" in the wait: said as what it is, never "not
            # ready yet" about an outline that will not come (R2-3 e).
            return sublime.status_message(outline_sentence(viewer))
        if tries <= 0:
            return sublime.status_message(
                "PdfPane: the outline is not ready yet -- try again")
        sublime.set_timeout(
            lambda: self._wait(window, viewer, tries - 1), 50)

    def _show(self, window, viewer):
        said = outline_sentence(viewer)
        if said is not None:
            return sublime.status_message(said)
        entries = viewer.outline
        cut_from = viewer.outline_gaps.cut_from

        # QuickPanelItem, not the two-line [title, "page N"] rows this had.
        # The page number is an ANNOTATION -- right-aligned on the same line,
        # the way Goto Symbol shows a line number -- so a row is half as tall
        # and twice as many entries fit on screen. Depth was four leading
        # spaces, which collapse in the panel's proportional font and made a
        # four-level outline look flat.
        items = [_outline_item(depth, title, page)
                 for depth, title, page, _spot in entries]
        if cut_from is not None:
            # The walk broke off: a last row that says so, true for a lost
            # object and a healthy title-less last item alike (R2-3 a);
            # picking it is a cancel.
            items.append(_outline_item(
                0, "\u2026 nothing more of the outline can be shown", cut_from,
                annotation="from p. %d" % cut_from))
        # The view he is in (F-OUTLINE): its page, and it jumps. The row the
        # panel opens on is the section the bar names for this view (his D2,
        # "ok, that's good"); with none, the first entry on the page nearest
        # his.
        place = viewer.place(self.view)
        here = place.current_page()
        start, (read, _gaps) = viewer.bar_section_index(place)
        if start is None or read is not entries:
            start = min(range(len(entries)),
                        key=lambda i: abs(entries[i][2] - 1 - here))

        # Where to come back to if the reader presses escape. Sublime does
        # not undo a plugin's scrolling, so the preview below has to.
        # The reader's position: a restore of Sublime's find may be pending,
        # the view still where the find put it (review of step 6, round 3).
        was = place.reader_position()
        left = place.reader_anchor()
        # J10 (precise jumps): Sublime highlights the start row INSIDE
        # show_quick_panel (RG2, 4215+4213) -- that is no preview of his,
        # and it moved the view at every ctrl+r. `moved`: a preview of his
        # did move it, so a cancel has something to put back.
        opening, moved = [True], [False]

        def jump(index, **how):
            found = _outline_entry_now(viewer, entries, index)
            if found is None:
                return False
            at, entry = found
            place.goto(entry[2], spot=entry[3], how=V.OUTLINE_JUMP,
                       section=("entry", at, viewer.outline_pair), **how)
            return True

        def chosen(index):
            # The cut's row is no entry: a cancel, before any lookup (R2-3 d).
            if 0 <= index < len(entries) \
                    and _outline_entry_now(viewer, entries, index) is not None:
                # Back returns to where he was before the panel: the preview
                # has already moved the view, so goto's own push would keep
                # the entry itself (NO-CLONE3, FINDING 4; master too).
                place.push_history(left)
                jump(index, remember=False)
                return
            # Cancelled -- or an entry the outline lost since the panel
            # opened (the review's F4): put the reader back, exactly, with
            # nothing pushed on Back -- if a preview moved him at all (a
            # bare open and Escape write nothing, so a held landing holds).
            if moved[0]:
                place.put_back(was)
            place.update_status()

        def previewed(index):
            if opening[0] or not 0 <= index < len(entries):
                return
            # keep_place=False, or arrowing through forty entries records
            # the last one as where the reader left off -- across restarts,
            # having navigated nowhere. See goto().
            if jump(index, remember=False, keep_place=False):
                moved[0] = True

        try:
            sublime.show_quick_panel(window, items, chosen, 0, start,
                                     previewed)
        finally:
            opening[0] = False


def outline_sentence(viewer):
    """What the outline command says in place of a panel, or None when it
    shows one: every sentence true (outlines of damaged PDFs, B-4), one
    helper for run, the wait and _show. "None of the outline's entries
    points to a page" only for a walk that ended clean; "this PDF has no
    outline" only when the walk printed no item at all."""
    name = os.path.basename(viewer.path)
    state = viewer.outline_state
    if state == "unsupported" or not viewer.backend.supports_outline:
        clause = V.backend_clause(viewer,
                                  lambda backend: backend.supports_outline)
        # Installing mutool cannot help when there is a clause (R3-4): it
        # says what can.
        return ("PdfPane: the %s backend cannot read outlines; %s"
                % (viewer.backend.name, clause or "install mutool for that"))
    if state != "ready":
        # Every other state that will not come ("failed", and whatever
        # _outline_unavailable names later) is said as what it is; one
        # still coming says nothing here.
        if _outline_unavailable(viewer):
            return "PdfPane: the outline of %s could not be read" % name
        return None
    if viewer.outline:
        return None
    gaps = viewer.outline_gaps
    if gaps.why == "loops":
        return ("PdfPane: the outline of %s loops back on itself and cannot "
                "be shown" % name)
    if gaps.why == "breaks" and not gaps.prefix_items:
        return ("PdfPane: the outline of %s could not be read -- it breaks "
                "off at its first entry" % name)
    if gaps.why == "breaks":
        # Read so far: only web links or entries that point nowhere -- but
        # what follows the break was never read, and may point to pages
        # (the review's F1): "none points to a page" would be a guess.
        return ("PdfPane: the outline of %s could not be read -- it breaks "
                "off before any entry that points to a page" % name)
    if gaps.printed:
        return ("PdfPane: none of the outline's entries points to a page in "
                "this PDF")
    return "PdfPane: this PDF has no outline"


def _outline_unavailable(viewer):
    """Will the outline not come for this document? The one test for the
    command's run and its wait alike (Part 1, F9), so a state added later
    cannot reach one and miss the other -- and leave the wait saying "not
    ready yet -- try again" about an outline that never will be."""
    return viewer.outline_state in ("failed", "unsupported") \
        or not viewer.backend.supports_outline


def _outline_entry_now(viewer, entries, index):
    """(position, entry) of the panel's entry `index` in the outline the
    Viewer holds NOW, or None (Part 1, B1). The panel lists the outline it
    was opened over; a reload's landing can replace it while the panel is
    up, and the old entry's page and spot in the new layout are the wrong
    ones once the sections moved (precise jumps L8). Re-found by its index
    when the lengths agree and its (depth, title) match there, else by
    (depth, title); gone, nothing."""
    current = viewer.outline
    depth, title = entries[index][:2]
    if current is entries:
        return index, current[index]
    if len(current) == len(entries) \
            and tuple(current[index][:2]) == (depth, title):
        return index, current[index]
    for at, entry in enumerate(current):
        if tuple(entry[:2]) == (depth, title):
            return at, entry
    return None


def _outline_item(depth, title, page, annotation=None):
    """One outline row, as a QuickPanelItem where the build allows it.

    `sublime.QuickPanelItem` is build 4083 and `annotation` came with it,
    both inside the >=4107 floor. `KindId` is 4132 and is NOT -- the
    floor-safe spelling of a kind is the plain `KIND_ID_*` integer, which
    has been there since 4050. Falling back to the old two-string row keeps
    an older build working rather than showing it a traceback.
    """
    label = ("\u2003" * max(0, int(depth))) + title
    try:
        return sublime.QuickPanelItem(
            label, annotation=annotation or "p. %d" % page,
            kind=_OUTLINE_KIND)
    except Exception:
        return [label, annotation or "page %d" % page]


# Depth is shown by indent; the kind tile is what gives every row the same
# left edge to indent FROM, so a nested entry reads as nested rather than as
# a differently-worded one.
_OUTLINE_KIND = (getattr(sublime, "KIND_ID_NAVIGATION", 6), "\u25b8", "Section")


class PdfPaneExtractTextCommand(PdfPaneBase):
    """Open the text layer of the current page, or of the whole document.

    The page image cannot be selected -- it is an image -- so this is how you
    copy out of a PDF here.
    """

    def run(self, edit, whole=False):
        viewer = self.loaded()
        if not viewer:
            return
        # It reads the file: asked in the declined state (Call 1), and its
        # result kept only from the claim (the declined-reload rule, 0.2).
        if not viewer.disk_allows("extract text") or viewer.read_refused():
            return
        pages = (list(range(1, viewer.n_pages() + 1)) if whole
                 else [viewer.place(self.view).current_page() + 1])
        window = self.view.window()
        sublime.status_message("PdfPane: extracting text...")
        version = viewer.version

        def work():
            try:
                # One batched call: a subprocess per page would be two minutes
                # for a 1000-page document.
                text = viewer.backend.text(viewer.path, pages,
                                           page_count=viewer.n_pages(),
                                           password=viewer.password)
                error = None
            except Exception as e:
                text, error = {}, str(e)
            after = V.file_state(viewer.path)
            if error:
                print("PdfPane: could not read the text of %s: %s"
                      % (viewer.path, error))
                sublime.set_timeout(
                    lambda: sublime.status_message(
                        "PdfPane: could not read the text%s"
                        % declined.reason(error)), 0)
                return
            # This is text to copy from, so it gets what the clipboard gets:
            # ligatures spelled out and standalone accents back on their
            # letters -- see pdftext.for_export.
            body = pdftext.for_export("\n".join(
                "=== page %d ===\n%s" % (n, text.get(n, "")) for n in pages))
            # His command's result: no tab made after a reload, so K-8 (F6).
            sublime.set_timeout(lambda: viewer.kept_read(
                version, after, "extracted",
                lambda: self.view.run_command("pdf_pane_extract_text",
                                              {"whole": whole}),
                lambda: self._show(window, viewer, body)), 0,
                late_line=True)

        threading.Thread(target=work, daemon=True).start()

    def _show(self, window, viewer, body):
        out = window.new_file()
        out.set_name("%s (text)" % os.path.basename(viewer.path))
        out.set_scratch(True)
        out.run_command("pdf_pane_replace", {"text": body})
        out.set_read_only(True)


class PdfPaneOpenExternalCommand(PdfPaneBase):
    """The escape hatch. PdfPane cannot fill a form, and the marks it makes
    are highlights and notes; the system viewer does the rest."""

    def run(self, edit):
        viewer = self.viewer()
        if not viewer:
            return
        try:
            if sys.platform == "win32":
                os.startfile(viewer.path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", viewer.path])
            else:
                subprocess.Popen(["xdg-open", viewer.path])
        except Exception as e:
            print("PdfPane: could not open %s externally: %s"
                  % (viewer.path, e))
            sublime.status_message("PdfPane: could not open externally%s"
                                   % declined.reason(e))


class _ExportRefused(Exception):
    """Export's refusal under the declined-reload rule: its line."""


class PdfPaneExportPngCommand(PdfPaneBase):
    """Write the current page out as a PNG at the current zoom, in the
    document's own colours, at the pixels it has on the screen (077: on a
    scaled display the screen's raster, its box's exact device px --
    render_width wide, or a page past the 40 Mpx bound at its bounded
    width, raster_dims)."""

    def run(self, edit, path=None):
        viewer = self.loaded()
        if not viewer:
            return
        # Asked before the path prompt in the declined state (Call 1).
        if not viewer.disk_allows("export a page") or viewer.read_refused():
            return
        page = viewer.place(self.view).current_page() + 1
        if path:
            self._export(viewer, page, path)
            return
        stem = os.path.splitext(viewer.path)[0]
        sublime.show_input_panel(
            self.view.window(), "Export page %d to:" % page, "%s-p%d.png" % (stem, page),
            lambda p: self._export(viewer, page, p.strip().strip('"')),
            None, None)

    def _export(self, viewer, page, path):
        if not path:
            return
        sublime.status_message("PdfPane: exporting page %d..." % page)
        version = viewer.version

        def work():
            try:
                # The document's own colours, as print gives them: an export
                # goes into someone else's document, and the tab's page
                # appearance is the reader's, not the page's. At the
                # pixels the page has on the screen (077: render_width).
                # At a display scale its exact size (077 rows): the
                # screen's raster, byte for byte, in the document's colours.
                dims = viewer.raster_dims(page - 1)
                rendered = viewer.backend.render(
                    viewer.path, [page], viewer.render_width,
                    invert=False, page_count=viewer.n_pages(),
                    password=viewer.password,
                    **({"dims": {page: dims}} if dims else {}))
                png = rendered.get(page)
                if not png:
                    raise IOError("the backend produced no image")
                # On this thread, before the PNG is written, like with like
                # (v5 0.2, A8): the file after the render against the claim
                # the export started from.
                refused = V.job_refusal(viewer, version, "exported",
                                        "export")
                if refused:
                    raise _ExportRefused(refused)
                with open(path, "wb") as f:
                    f.write(png)
                message = "PdfPane: wrote %s" % path
            except _ExportRefused as e:
                message = str(e)
            except Exception as e:
                message = "PdfPane: export failed: %s" % e
            # The PNG is written (or not) already: a late delivery says what
            # happened, its own message, not K-8's "nothing changed" (F6).
            sublime.set_timeout(lambda: sublime.status_message(message), 0,
                                late_line=message)

        threading.Thread(target=work, daemon=True).start()


# The self-check lives in selfcheck.py, which defines pdf_pane_selfcheck.
# Commands are registered by class name across every module of core/ (boot.py
# exports them all), so a second PdfPaneSelfcheckCommand here would be two
# classes of one name: core/__init__.plugins() refuses that as an ImportError.


# ----------------------------------------------------------------- lifecycle

def too_old():
    """Is this Sublime older than the package supports?

    Checked in every entry point, not only in plugin_loaded: returning early
    from there leaves the listeners and commands registered, so on ST3 the
    package went on hijacking every PDF and reported the resulting
    AttributeError (subprocess.run does not exist in the 3.3 host) as
    "no PDF renderer found", which sends the reader looking for a renderer
    they already have.
    """
    try:
        return int(sublime.version()) < MIN_BUILD
    except (TypeError, ValueError):          # pragma: no cover
        return False


def carry_out(vouched=False):
    """boot.py's hand-over, taken at the unload before anything stops: plain
    data only, each part on its own (SUB+ C-1 to C-15, as rerun/subplus.md
    17.2 sorts them). Every unload: each tab's carry and CLOSED. Only a
    vouched one -- the same code loads again in this same call: the
    kept-tab state, the find fallback, the read-backs in flight, and the
    renderer found, which the next generation keeps only if renderer.py is
    unchanged. No save in flight crosses (18): its tabs are left by
    _leave_open_saves."""
    out = {"format": V.HANDOFF_FORMAT}
    parts = [("views", lambda: V.carry_out(vouched)),
             ("closed", V.carry_closed), ("matches", matches.carry_out)]
    if vouched:
        parts += [("kept", V.carry_kept), ("fallback", findui.carry_fallback),
                  ("reading", V.carry_reading), ("backend", V.carry_backend)]
    for name, read in parts:
        try:
            out[name] = V._require_plain(read(), name)
        except Exception as e:
            print("PdfPane: the reload could not carry %s (%s)" % (name, e))
    return out


def plugin_loaded(handoff=None):
    """The generation's start. `handoff`: what boot.py took from the one
    before it (carry_out), or None -- a start, or a hand-over of another
    form. Taken first, part by part, before anything is rebuilt."""
    if too_old():
        print("PdfPane needs Sublime Text %d or newer; this is %s. Nothing "
              "in the package will do anything on this build."
              % (MIN_BUILD, sublime.version()))
        return
    handoff = handoff or {}
    # The header every page is drawn with, before any page is: his
    # page_gap and page_title_size, read once (inline pages, S2).
    try:
        V.header_from_settings()
    except Exception:
        traceback.print_exc()
    for name, take in (("views", V.carry_in), ("kept", V.take_kept),
                       ("fallback", findui.take_fallback),
                       ("reading", V.take_reading), ("closed", V.take_closed),
                       ("backend", V.take_backend),
                       ("matches", matches.carry_in)):
        try:
            take(handoff.get(name))
        except Exception:
            traceback.print_exc()
    # The asks the generation before left pending, from their mirror, before
    # any _loaded erases it (the declined-reload rule, V9-4): a plugin
    # reload only, which hands its tabs over.
    try:
        V.take_pending_asks(handoff.get("views") if "views" in handoff
                            else None)
    except Exception:
        traceback.print_exc()
    # A view a modal of the generation before held save_on_focus_lost false
    # on gets its own state back (Call 21).
    V.restore_held_at_load()

    # Only if there is something to rebuild. Discovery is several
    # subprocesses -- up to four wsl.exe spawns on Windows, each able to cold
    # start the VM -- and running it at every Sublime start for someone who
    # never opens a PDF is a cost they did not ask for. A PdfPane tab from
    # the last session is the one thing that needs it before the user acts.
    # Sublime's own decision is read first, before anything of PdfPane's
    # touches a buffer and before discovery makes rebuild_views wait.
    V.judge_all()
    # Y on every view of every keyed buffer, before anything can save one.
    V.y_sweep()
    if any(view.settings().get("pdf_pane_path")
           for window in sublime.windows() for view in window.views()):
        rebuild_at_start()

    # A changed backend preference or tool path should not need a restart.
    # Existing tabs keep the backend they opened with; close every tab of it
    # and open it again to move it (PdfPane: Reload keeps it).
    V.settings().add_on_change("pdfpane", _settings_changed)
    V.appearance_settings_changed()
    _synctex_seen[0] = _synctex_settings()
    # And the reader's COLOUR SCHEME, which until 2026-08-28 reached no code
    # path in this package at all: a re-theme left every page sitting on the
    # old scheme's colour until something unrelated redrew it. There is no
    # event for a scheme change -- it is a Preferences key like any other,
    # so this is the only way to hear about it. preferences_changed reads
    # nothing inside this callback, where the scheme is still the old one
    # (36 of 36); it queues a first reading for when the set has returned
    # and arms the settle timer, whose pass acts on the reading that stays:
    # the picker's preview changes Preferences on every entry it rests on.
    sublime.load_settings(PREFERENCES).add_on_change(
        "pdfpane", V.preferences_changed)
    # Each window's .tex in front gets a look, and the "looking for the
    # PDF" keys a generation before left go (findpdf FW5, check class 3
    # #7).
    try:
        findpdf.sweep()
    except Exception:
        traceback.print_exc()


def rebuild_at_start():
    """plugin_loaded's rebuild of the PdfPane tabs. Off Windows, as it always
    was: once this system's discovery has answered (the brief's byte-identical
    start; the review's F3). On Windows, at once: each tab waits on its own
    PDF's location, looked up at this first need, and a tab that sleeps
    neither waits nor starts one (the tool map's R-LOOK (a), W8:
    V._rebuild_one)."""
    if sys.platform == "win32":
        V.rebuild_views()
    else:
        V.with_backend(V.rebuild_views)


PREFERENCES = "Preferences.sublime-settings"


# The synctex settings the last callback saw: only their move drops the
# synctex answer (hue rev3, F9).
_synctex_seen = [None]


def _synctex_settings():
    settings = V.settings()
    return (settings.get("synctex"), settings.get("synctex_path"),
            settings.get("wsl_synctex_paths"))


# restyle_all inside this callback is safe: a PdfPane setting is not a
# scheme input, so the scheme read here is the current one.
def _settings_changed():
    # His page_gap and page_title_size, read once, then every open
    # document drawn at them (inline pages, S2).
    V.header_from_settings()
    V.regap_all()
    # The tick's own settings (poll_ms, cache_budget_mb, prefetch_pages):
    # read again at their next use (#4's C1).
    V.forget_tick_settings()
    # Every location looked up so far looks again when a setting it reads
    # changed (the tool map's R-LOOK (b)); no other ever does.
    V.discover_all(force=True)
    # Someone who has just filled in synctex_path would otherwise keep the
    # "not found" answer for the rest of the session -- discovery is cached
    # and there is no other way to drop it. Only when a synctex setting
    # moved: every page-appearance write lands here too (hue rev3, F9); and
    # for a path, only the locations whose probe read what moved.
    seen = _synctex_settings()
    if seen != _synctex_seen[0]:
        flag_moved = _synctex_seen[0] is None \
            or seen[0] != _synctex_seen[0][0]
        _synctex_seen[0] = seen
        V.forget_synctex(moved=not flag_moved)
    V.appearance_settings_changed()     # a hand edit counts as a choice
    # The tabs in sight only (UI A6): Sublime runs this callback inside the
    # set of every choice (as measured for Preferences' and a tab's own
    # callbacks), and page_appearance is the one PdfPane setting restyle
    # reads. Every other tab re-resolves at its activation.
    V.restyle_all(in_sight_only=True)


def give_back_name(name, pdf):
    """The name a buffer is given back after boot.py took it off its PDF
    (SUB+ D-2'), asked of the live generation: its own name, unless that
    names no document -- no name, REFUSAL, or a temp file of a save -- and
    then its PDF. A PDF renamed and restored without a save keeps the name
    it has: attach follows it. boot.py holds a copy for a load with no
    core, pinned equal."""
    if not name or savenet.names_the_refusal(name) \
            or savenet.names_a_decoy(name):
        return pdf
    return name


def buffer_facts(views):
    """M-1, for boot.py's detach: (PdfPane's, a save open) for the buffer
    these views show -- the save guard's own test at a pre (pdfpane_buffer,
    its three routes), and this generation's ledger or a dead one's mark
    (stuck), never the mark alone: a mark the finish failed to erase is no
    save, and a record whose mark failed to set is one."""
    ours = any(V.pdfpane_buffer(view) for view in views)
    return ours, ours and (V.saving(views[0]) or V.stuck(views[0]))


def _resting_name(view, gap):
    """A''': where an open save's tab is to rest once this generation is
    gone, from its own ledger: a held save under PdfPane's own hold, the
    name Sublime gave it (file_name(), exactly); a diverted one, its decoy;
    anything else -- a refusal at the T-child, a Save As in flight, a
    stuck save -- REFUSAL."""
    if gap.kind == "held" and gap.holds:
        # Its name exactly -- or REFUSAL if it has none: a three-item mark
        # with no name would be read as no mark (review F4).
        return view.file_name() or PdfPaneListener.REFUSAL
    if gap.kind == "diverted" and gap.decoy:
        return gap.decoy
    return PdfPaneListener.REFUSAL


def _rest_save_as(view, gap):
    """C-7 ((C)): a Save As record dying with this generation leaves its
    finished copy in TEMP -- nothing deletes it, for the record that would
    is gone -- and names it on the buffer's views (V.rest_save_as_copy), for
    S-6's line. The identity is asked once, here, for the wording only: a
    target proven "same" is named by the PDF's own path."""
    if gap.kind != "save as" or gap.save_as is None:
        return
    # WS-3: the byte copy beside a whole copy is the PDF's bytes, of no use
    # to him: it goes; the whole copy is his annotated PDF, kept and named.
    PdfPaneListener._discard_byte_copy(gap)
    if gap.went_over:
        return
    target, ours, made = gap.save_as[:3]
    if made is None:
        return
    same = savenet.identity_answer(target, ours) == "same"
    V.rest_save_as_copy(view, made[0], ours if same else target)


def _leave_open_saves():
    """At every unload, while this generation still knows its records,
    each open save's buffer is left so that no later generation need read
    anything from the world to know it (A'''): every view of it gets this
    generation's mark with the save's resting name (_resting_name), and a
    stuck tab's refused saves put it back there (S-5). No view with a
    record is retargeted (K-2): S-9's 15b park went with 15b (F1-ii), for
    no save is ever named at a PDF another program can let go of. Then
    S-5' rests the stuck views that have none (_rest_stuck_views). Each
    view on its own: one view's raise never keeps the next."""
    for window in sublime.windows():
        for view in window.views(include_transient=True):
            gap = V.SAVES.get(view.buffer_id())
            # A stuck record writes no mark (S-5): its buffer's is the
            # earlier generation's, with its resting name, and stays so --
            # stuck under the next generation too (review F2 (a)).
            if gap is None or gap.kind == "stuck":
                continue
            try:
                V.rest_mark(view, _resting_name(view, gap))
            except Exception:
                traceback.print_exc()
            try:
                _rest_save_as(view, gap)
            except Exception:
                traceback.print_exc()
    _rest_stuck_views()


def _rest_stuck_views():
    """S-5' (B44): an API Save As of a stuck tab renames it with no pre and
    no post (R-2, 4/4), so it can rest named at its target -- a new file, or
    the PDF itself -- and while PdfPane is off a save there writes its page
    lines with nothing to guard it. So at every unload, its own loop: a
    stuck, named view whose buffer has no record (K-2: a view with one is
    never retargeted), named at its PDF (any spelling) or at a file that
    does not exist, and not at its resting place, goes back there by a
    plain retarget. A tab named at another existing file -- his own, saved
    as while off -- is left (F4). One try per view; the name read again
    after, and a line if the tab still names where it should not."""
    for window in sublime.windows():
        for view in window.views(include_transient=True):
            try:
                if view.buffer_id() in V.SAVES or not V.stuck(view):
                    continue
                name = view.file_name()
                if name is None:
                    continue                # nameless: nothing a save hits
                place = V.resting_place(view)
                if place is None or name == place:
                    continue
                pdf = next((other.settings().get("pdf_pane_path")
                            for other in V.buffer_views(view)
                            if other.settings().get("pdf_pane_path")), None)
                at_pdf = pdf is not None and \
                    savenet.names_the_pdf(name, pdf) != "not"
                if not at_pdf and os.path.exists(name):
                    continue                # his own file (F4)
                try:
                    view.retarget(place)
                except Exception:
                    traceback.print_exc()
                if view.file_name() != place:
                    print("PdfPane: could not take %s off this tab -- do not "
                          "save it until PdfPane runs again"
                          % os.path.basename(pdf or name))
            except Exception:
                traceback.print_exc()


def plugin_unloaded():
    try:
        _leave_open_saves()
    except Exception:
        traceback.print_exc()
    # No look of this generation answers after it (findpdf FG1).
    findpdf.shutdown()
    # No view is left with save_on_focus_lost held false by a modal of ours
    # once PdfPane is gone (Call 21, review4 E4): now, or at the return of
    # the box still up.
    V.restore_held_at_unload()
    # No hold is released here (S-3, K-2): an unload can come inside a
    # save's gap (RS-gap), and a hold released then could come before
    # Sublime's write. A save still open keeps its holds -- plain ints of
    # this generation's record, which nothing closes -- until the process
    # exits.
    V.settings().clear_on_change("pdfpane")
    sublime.load_settings(PREFERENCES).clear_on_change("pdfpane")
    # Find All's lists were carried (carry_out, before this): none acts on
    # what the Viewers' close tells it now.
    matches.shutdown()
    V.shutdown()
    # Sublime may still run this generation's commands (a reload started
    # from Python, M2): from here each says STALE and does nothing (F2),
    # but the generation_free edit helpers the next generation runs.
    V.stop_commands()
    # The self-check's own probe phantoms, which outlive the report tab.
    try:
        selfcheck.forget_phantoms()
    except Exception as e:                      # pragma: no cover
        print("PdfPane: could not clear the self-check phantoms:", e)


def at_exit():
    """Sublime's exit. Neither plugin_unloaded nor atexit runs then (4215,
    Windows, a normal exit: rig 'Scratch at exit', 2026-11-21, 3/3). With
    hot_exit 'always' only the listeners' on_exit runs; with it false, every
    view's on_pre_close and on_close run first, inside the exit command, and
    a tab's hand-over can start a geometry read then (both measured: the
    rig's lifecycle.txt, relay 2026-11-23; 'only_on_quit' never run).
    on_exit runs after the API is shut down, and its output goes to a log
    file that Sublime keeps only when something was printed. So this runs
    the unload steps whose absence leaves something on disk, or a page
    saying something false, and only those, in boot's order (printing's,
    then G-5), plus the exit-only start gate (E1) between them: no wsl.exe
    is started suspended after it, and one in its window is resumed before
    the host can die. Then the exit's end of the readers (R-READ-END): every
    Viewer's read in flight is killed with no wait -- a native mutool.exe is
    in no job and ran on for seconds -- and none starts after; no writer is
    one. It makes no sublime call and prints nothing but a failed step's
    traceback.

    Each step is guarded on its own, so that the next one still runs after a
    failure. The guard catches BaseException: Sublime's own wrapper
    (add_profiling) catches only Exception, and a SystemExit (_scratch_held's
    after the stop) would skip every later package's on_exit and Sublime's
    log. Each step is idempotent, so a plugin_unloaded after this does no
    harm."""
    for step in (printing.at_exit, R.close_start_gate, R.end_readers,
                 R.release_scratch):
        try:
            step()
        except BaseException:
            traceback.print_exc()

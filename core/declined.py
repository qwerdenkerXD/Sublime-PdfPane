"""The declined-reload rule's parts that need no editor: what PdfPane does
when its PDF changed on disk and the tab has not reloaded.

The design is `changed-on-disk/design.md` (v9, with v5, v4 and v1.1 where it
says "as v5"); docs/PLAN.md has the record. What this module holds:

  * **decide** -- poll's tick, as one function of what it read: missing,
    the claim again, not complete, the tab asks first (unsaved marks, or
    always_prompt_for_file_reload), `reload_on_change` (design 0.3; F1,
    2026-11-20). Every outcome is a state name, and a reload.
  * the **lines and texts** -- the held line of the declined state, the
    replies of an explicit action in each state, the dialog's text, the
    ask after a refused save, the one warning, a one-shot's and Export's
    and Print's lines, Find's stopped line. One place, so a row can read
    them back.
  * **in_our_modal** and **focus_lost_save** -- the cause of a refused save,
    read from the call stacks at its pre (design 1.5): the `pdfpane_modal`
    frame on the pre's own stack (a), and on the async thread a
    `View.run_command('save')` below a listener's `on_deactivated_async`
    (b). By function and module names and the call relation, never by a
    line or a code object, so a modal that outlived a plugin reload is
    still recognised (V9-4). Every read is wrapped: a fault is "his".
  * **Deactivations** -- each view's FIFO of deactivations, tagged ours or
    his, popped by PdfPane's own on_deactivated_async (1.5 b).
  * **Asks** -- 1.5's show, pending, absorb and release: `focus`, the close
    scopes per window, the PdfPane modals out, the pending records, one per
    buffer, oldest first.

No `sublime` import: tests/test_declined.py runs every rule here headless.
"""

import collections
import os
import re
import threading


# -- the states (design 0.3) -------------------------------------------------

CLAIMED = "claimed"
WRITING = "writing"
RELOADING = "reloading"
CHANGED = "changed"
GONE = "gone"
STATES = (CLAIMED, WRITING, RELOADING, CHANGED, GONE)

#: decide's verdict when the tab is to be reloaded (step 5).
RELOAD = "reload"


def decide(claim, now, complete, asks_first, reload_on_change,
           failed_at=None):
    """Poll's tick (design 0.3, v4's steps): what the file `now` is, as
    (mtime_ns, size) or None for missing, against the tab's `claim`.

      1. missing -> GONE;
      2. the claim again -> CLAIMED (a put-back);
      3. not `complete` (the file does not END with %%EOF: the strict rule,
         renderer.ends_with_eof, EOF 1.1) -> WRITING, readers wait;
      4. the tab asks first (`asks_first`: unsaved marks, or
         always_prompt_for_file_reload on) -> CHANGED, so that his answer
         to PdfPane's ask decides (Q2 as of 2026-11-20, F1: Sublime's box
         no longer comes for a PdfPane tab);
      5. `reload_on_change` -> RELOAD, unless a reload of exactly this file
         failed (`failed_at`: no retry of it); otherwise CHANGED.

    `complete` is tri-state: None (the file could not be read now) is no
    verdict, and no caller passes it -- the tick reads again next time
    (EOF 1.2); here it would count as not complete.
    """
    if now is None:
        return GONE
    if claim is not None and tuple(now) == tuple(claim):
        return CLAIMED
    if not complete:
        return WRITING
    if asks_first:
        return CHANGED
    if reload_on_change and (failed_at is None
                             or tuple(now) != tuple(failed_at)):
        return RELOAD
    return CHANGED


# -- the lines and texts -----------------------------------------------------

#: The declined state's own held status key, on every view of the buffer.
DISK_STATUS = "pdfpane_disk"


def _base(path):
    return os.path.basename(path or "")


#: What a line of the PDF's tab says that is not true on the .tex, as
#: whole words: "this tab", and "Reload" -- the command PdfPane: Reload,
#: which acts on the view it runs in; from a .tex it is not even offered.
_NOT_TRUE_THERE = re.compile(r"\b[Tt]his tab\b|\bReload\b")


def told_on_source(line, pdf_path, names=()):
    """A line of the PDF's tab as it is told on the view a forward-search
    press came from (the .tex's `pdfpane_forward`), true there (the review
    of fwd-refuse, F1, 2026-12-12): "this tab" would be the .tex, so it
    names the PDF's tab -- "x.pdf's tab" -- and a remedy that is PdfPane:
    Reload, which does nothing from the .tex (not visible, not enabled, its
    run returns there), says where it works -- "PdfPane: Reload in x.pdf's
    tab reads it again", "Reload in x.pdf's tab, then search again". Every
    other remedy works from the .tex and stays. The PDF's own bar keeps its
    words. The PDF's path and name and `names` (the .tex's) are never
    rewritten, so a file called "this tab.pdf" keeps its name."""
    name = _base(pdf_path)
    if not line or not name:
        return line
    kept = sorted({each for each in (pdf_path, name) + tuple(names) if each},
                  key=len, reverse=True)
    parts = re.split("(%s)" % "|".join(map(re.escape, kept)), line)
    tab = "%s's tab" % name

    def replacement(match):
        # One pass, the replacement chosen per match: the text put in (it
        # holds the PDF's name) is never scanned again, so "Reload.pdf"
        # keeps its name (the re-review of 81ffc9e).
        return "Reload in " + tab if match.group() == "Reload" else tab
    return "".join(part if index % 2
                   else _NOT_TRUE_THERE.sub(replacement, part)
                   for index, part in enumerate(parts))


#: disk_line's remedy, said by itself where the marks are not known
#: (unverified-design 3, row 10).
DISK_REMEDY = "PdfPane: Reload reads it again"


def disk_head(path):
    """disk_line's fact."""
    return ("PdfPane: %s changed on disk (its date or size) since this tab "
            "read it" % _base(path))


def disk_line(path):
    """The held line of the declined state (0.4)."""
    return "%s -- %s" % (disk_head(path), DISK_REMEDY)


# The facts a tab's lines say while its marks or its document are not
# known (unverified-design 5): one home, each line adds its own act.
#: No geometry yet, or a Viewer still to come.
LOADING_FACT = "PdfPane: %s has not finished loading"
#: A keyed tab with no Viewer once discovery has answered (a kept tab).
NOT_OPEN_FACT = "PdfPane: %s is not open in this tab"
#: The file is not there right now.
MISSING_FACT = "PdfPane: %s is not there right now"
#: Its location's answer: no renderer.
NO_RENDERER_FACT = "PdfPane: no renderer yet"
#: A read of the marks is coming.
READING_FACT = "PdfPane: %s's marks are still being read"
#: The marks' read failed.
READ_FAILED_FACT = "PdfPane: %s's marks could not be read"
#: None of the known states (unverified-design 3, row F).
MARKS_NOT_READ_FACT = "PdfPane: %s's marks are not read"
#: The file turned into a password PDF under an open tab (item P).
PASSWORD_NOW_FACT = "PdfPane: %s needs a password now"


#: What a tool's text too long or multi-line for the bar leaves there
#: (B-1): the full text is on the console.
SEE_CONSOLE = " -- see the console"


class SaidText(str):
    """The text of a failure in PdfPane's own words (renderer.Said), kept
    marked when the exception becomes a string (said_text), with its
    `brief`, the bar's form, when it has one."""
    said = True
    brief = None


def said_text(error):
    """`error`'s text, marked when it is PdfPane's own sentence (its
    `said` and its `brief`), else the plain string."""
    text = str(error) or error.__class__.__name__
    if not getattr(error, "said", False):
        return text
    said = SaidText(text)
    said.brief = getattr(error, "brief", None)
    return said


def bar_said(error):
    """What the bar shows of `error`: its `brief` when PdfPane's sentence
    has one (renderer.Said: the console prints the whole), else its
    text."""
    return getattr(error, "brief", None) or str(error)


def reason(error):
    """A tool's text on the bar (batch 3, B-1): " (<text>)" when it is one
    line of at most 100 characters, else " -- see the console" -- never a
    newline, for the bar ends a status value at its first one (rig F:
    mutool's multi-line stderr showed only "warning: trying to repair broken
    xref" and hid every key after it). The caller prints the full text.
    PdfPane's own sentence (`said`: renderer.Said, SaidText) is written for
    the bar, its cause and its remedy: one line of it passes whole,
    whatever its length (review S-2), as its `brief` when it has one (the
    bar form of a sentence too long for the bar); the newline rule holds
    for it too."""
    # clipboard.error_text's rule: an exception with no message is named by
    # its class, never an empty bracket (batch 4, the Deferred sweep).
    text = (bar_said(error) or (type(error).__name__
                                if isinstance(error, BaseException) else "")
            ).strip() if error is not None else ""
    one_line = text and "\n" not in text and "\r" not in text
    if one_line and (len(text) <= 100 or getattr(error, "said", False)):
        return " (%s)" % text
    return SEE_CONSOLE


#: What a failed read of the file is told to do: the remedy of
#: failed_line and again_line.
RELOAD_TRIES = "PdfPane: Reload tries again"


def with_remedy(said, error, remedy):
    """`said`, then `error`'s reason (reason()), then `remedy`: "<said>
    (<text>) -- <remedy>", or "<said> -- see the console; <remedy>"."""
    why = reason(error)
    if why == SEE_CONSOLE:
        return "%s -- see the console; %s" % (said, remedy)
    return "%s%s -- %s" % (said, why, remedy)


def failed_head(path):
    """failed_line's fact, without the reason."""
    return "PdfPane: %s changed on disk and could not be read" % _base(path)


def failed_line(path, error):
    """A reload that failed: the declined state with its reason (0.3)."""
    return with_remedy(failed_head(path), error, RELOAD_TRIES)


def again_head(path):
    """again_line's fact, without the reason."""
    return "PdfPane: could not read %s again" % _base(path)


def again_line(path, error):
    """A re-read of the file the tab claims that failed, the file unchanged
    (_reloaded's claim branch): master's line, with failed_line's remedy
    (triage 029 (a))."""
    return with_remedy(again_head(path), error, RELOAD_TRIES)


def password_now_line(path, remedy):
    """Item P: the file turned into a password PDF under an open tab --
    the fact, and the remedy when there is one (password_now_remedy)."""
    fact = PASSWORD_NOW_FACT % _base(path)
    return "%s -- %s" % (fact, remedy) if remedy else fact


def gone_line(path):
    """Master's line for a file that is not there."""
    return "PdfPane: %s is no longer on disk" % _base(path)


def press_dropped_line(line, state):
    """The held `line` of `state` when a forward search kept while a build
    wrote the PDF was dropped there, the build having ended declined
    (review2 N1): the line says it was not run."""
    if state == GONE:
        return line + " -- the forward search was not run"
    return (line + " -- the forward search was not run; Reload, then "
            "search again")


#: EOF 2: no change the poll saw for this long moves WRITING's line to the
#: "quiet" tier (his answer of 2026-11-25: 30 s, and the quiet line is held
#: on the bar).
WRITING_QUIET_S = 30


def writing_line(path, tier="writing"):
    """WRITING's line (EOF 2, 3), by tier -- each says only what PdfPane
    observed, and none names Reload: "writing" (the poll saw the file change
    less than WRITING_QUIET_S ago, or has not seen it yet), "quiet" (no
    change seen for WRITING_QUIET_S), "stopped" (the file is as PdfPane's
    stopped save left it), "unread" (the poll saw it change and could not
    read it: nothing is said about its bytes)."""
    name = _base(path)
    if tier == "quiet":
        return ("PdfPane: %s on disk does not end with %%%%EOF and has not "
                "changed for %d s -- it may be cut short or have bytes after "
                "its end" % (name, WRITING_QUIET_S))
    if tier == "stopped":
        return ("PdfPane: %s on disk does not end with %%%%EOF ever since "
                "PdfPane stopped its save -- it may be damaged" % name)
    if tier == "unread":
        return ("PdfPane: %s changed on disk and could not be read just now"
                % name)
    return "PdfPane: %s on disk does not end with %%%%EOF" % name


def unreadable_line(path):
    """The ask's Reload answered while the file cannot be read at that
    moment (_answered, EOF 1.2): nothing reloaded, nothing decided."""
    return ("PdfPane: %s could not be read just now -- it was not reloaded"
            % _base(path))


def reloading_line(path):
    return ("PdfPane: %s is being read again -- try again in a moment"
            % _base(path))


def paused_head(path):
    """paused_line's fact."""
    return "PdfPane: %s is changing on disk" % _base(path)


def paused_line(path):
    """An explicit action while reads are paused (v5 0.2)."""
    return "%s -- try again in a moment" % paused_head(path)


MARKS_SENTENCE = (" Your unsaved marks stay, but after a reload they may "
                  "sit on moved text.")


def action_text(path, verb, marks, again=True):
    """The explicit action's dialog (v4 1.1): `verb` is what it cannot do
    ("copy text", "highlight there", ...), `marks` whether unsaved marks
    exist. Forward search passes `again` False: it repeats itself after
    the Reload (master's on_stale)."""
    text = ("%s changed on disk (its date or size) since this tab read it. "
            "This tab shows the version it read, so PdfPane cannot %s from "
            "it.%s\n\nReload it now?" % (_base(path), verb,
                                         MARKS_SENTENCE if marks else ""))
    if again:
        text += " Then %s again." % verb
    return text


def save_ask_text(path, marks, save_as=False):
    """ctrl+s's and ctrl+shift+s's ask before anything starts (1.2; v4
    1.1, Save's variant)."""
    if save_as:
        what = "PdfPane cannot make a copy of it"
        again = "Then Save As again."
    elif marks:
        what = "your unsaved marks cannot be saved into it"
        again = "Then save again."
    else:
        # Dirty with nothing to write (the better undo, B10): the save is
        # meaningful after the reload -- it moves the save point.
        what = "this tab's save cannot be made"
        again = "Then save again."
    return ("%s changed on disk (its date or size) since this tab read it. "
            "This tab shows the version it read, so %s.%s\n\nReload it now? "
            "%s" % (_base(path), what, MARKS_SENTENCE if marks else "",
                    again))


def refused_text(path, marks, save_as=False):
    """The ask after a refused save, one for every route (1.3)."""
    if save_as:
        return ("%s changed on disk (its date or size) since this tab read "
                "it, so the copy was not made.%s\n\nReload it now? Then Save "
                "As again." % (_base(path), MARKS_SENTENCE if marks else ""))
    return ("%s changed on disk (its date or size) since this tab read it, "
            "so your unsaved marks were not saved into it.%s\n\nReload it "
            "now? Then save again." % (_base(path),
                                       MARKS_SENTENCE if marks else ""))


def warning_line(path):
    """The one warning (0.5)."""
    return ("PdfPane: %s changed on disk -- your marks may have moved or "
            "gone; check them" % _base(path))


def oneshot_line(path, done):
    """A one-shot thrown away by an outside change (v5 0.2): `done` is
    "copied", "highlighted" or "extracted"."""
    return ("PdfPane: %s changed on disk while PdfPane read it -- nothing "
            "was %s" % (_base(path), done))


def job_moved_line(path, did):
    """Export's or Print's refusal, the file moved (v5 0.2): `did` is
    "exported" or "printed"."""
    return ("PdfPane: %s changed on disk while PdfPane %s it -- nothing was "
            "written. PdfPane: Reload reads it again" % (_base(path), did))


def job_saved_line(path, did, again):
    """Export's or Print's refusal, his own save during the job."""
    return ("PdfPane: %s was saved while PdfPane %s it -- %s again"
            % (_base(path), did, again))


def find_stopped_line(path, page, n):
    """A walk that needs pages it cannot read in the declined state (v5
    0.4, A6). `page` is 1-based."""
    return ("PdfPane: %s changed on disk -- search stopped at page %d of %d; "
            "PdfPane: Reload reads it again" % (_base(path), page, n))


# -- the cause, from the call stacks (design 1.5) ----------------------------

#: The marker: every PdfPane modal is called through one helper of this
#: name, in core/viewer.py; its frame on a stack means "in one of our
#: modals", and its local `about_buffer` which buffer that modal is about.
MODAL_NAME = "pdfpane_modal"
MODAL_MODULE = ".core.viewer"
MODAL_LOCAL = "about_buffer"


def in_our_modal(frame):
    """(True, about_buffer) when the stack from `frame` up holds the
    marker -- the innermost one -- else None. By the frame's function name
    and its module's, never its code object (V9-4). Never raises; a frame is
    never kept."""
    f = frame
    try:
        while f is not None:
            if f.f_code.co_name == MODAL_NAME and str(
                    f.f_globals.get("__name__", "")).endswith(MODAL_MODULE):
                return (True, f.f_locals.get(MODAL_LOCAL))
            f = f.f_back
        return None
    except Exception:
        return None
    finally:
        del f, frame


def focus_lost_save(frame, view_class, listener_classes):
    """Signature (b)'s frames on one thread's stack, from its top `frame`
    down: a `run_command` of `view_class` (sublime.View, in module
    `sublime`) whose locals give the command "save", and below it, at any
    depth, an `on_deactivated_async` whose `self` is one of
    `listener_classes` (EventListener, ViewEventListener).
    (the View in that frame, the listener, the save's args -- what tells a
    quiet saver from a loud one, Calls 18, 20) or None. Never raises; no
    frame is kept."""
    f = frame
    saving = args = None
    try:
        while f is not None:
            name = f.f_code.co_name
            if saving is None:
                if name == "run_command" and f.f_globals.get(
                        "__name__") == "sublime":
                    local = f.f_locals
                    view = local.get("self")
                    if local.get("cmd") == "save" \
                            and isinstance(view, view_class):
                        saving, args = view, local.get("args")
            elif name == "on_deactivated_async":
                listener = f.f_locals.get("self")
                if isinstance(listener, listener_classes):
                    return (saving, listener, args)
            f = f.f_back
        return None
    except Exception:
        return None
    finally:
        del f, frame


class Deactivations:
    """Each view's FIFO of deactivations, tagged True (ours: it came in one
    of our modals) or False (his), and the one PdfPane's own
    on_deactivated_async popped last (1.5 b). The pushes are the UI
    thread's, the pops the async thread's, the reads the UI thread's again:
    under one lock. Dropped at on_close (V8-6); empty after a plugin reload,
    where a held save is his (Call 13)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._fifo = {}
        self._last = {}

    def push(self, view_id, ours):
        with self._lock:
            self._fifo.setdefault(view_id, collections.deque()).append(
                bool(ours))

    def pop(self, view_id):
        with self._lock:
            fifo = self._fifo.get(view_id)
            self._last[view_id] = fifo.popleft() if fifo else None

    def head(self, view_id):
        with self._lock:
            fifo = self._fifo.get(view_id)
            return fifo[0] if fifo else None

    def last_popped(self, view_id):
        with self._lock:
            return self._last.get(view_id)

    def ours_left(self, view_id):
        """Is an ours-tagged deactivation of the view still unanswered?"""
        with self._lock:
            return any(self._fifo.get(view_id, ()))

    def drop(self, view_id):
        with self._lock:
            self._fifo.pop(view_id, None)
            self._last.pop(view_id, None)

    def views(self):
        with self._lock:
            return set(self._fifo) | set(self._last)


# -- our modals hold the focus-lost setting (1.5, Call 21) -------------------

#: The view setting PdfPane holds false while its modal is up, and where each
#: view's own state is kept meanwhile: ["own", value] when the view had its
#: own value, ["inherited", value] when it read Preferences' (value: what it
#: read, which signature (a) still asks).
SOFL = "save_on_focus_lost"
SOFL_HELD = "pdf_pane_sofl_held"


def sofl_kept(value, inherited):
    """What `pdf_pane_sofl_held` keeps for a view that read `value`, and
    `inherited` with its own erased: "inherited" when they agree (restoring
    by erasing gives the same value), else its own."""
    if value == inherited:
        return ["inherited", value]
    return ["own", value]


def sofl_restore(settings):
    """Put a held view's own state back from what it kept, and forget it.
    True when it was held."""
    kept = settings.get(SOFL_HELD)
    if not isinstance(kept, list) or not kept:
        return False
    if kept[0] == "own" and len(kept) > 1:
        settings.set(SOFL, kept[1])
    else:
        settings.erase(SOFL)
    settings.erase(SOFL_HELD)
    return True


def sofl_value(settings):
    """The view's save_on_focus_lost as it was before any hold: what
    signature (a) reads (1.5 a)."""
    kept = settings.get(SOFL_HELD)
    if isinstance(kept, list) and len(kept) > 1:
        return kept[1]
    return settings.get(SOFL)


def answered_tag(deactivations, view_id, after_ours):
    """The deactivation a focus-lost save of `view_id` answers (1.5 b):
    the one PdfPane popped last when PdfPane's on_deactivated_async has run
    in this dispatch already (`after_ours`: the saver is a
    ViewEventListener, or an EventListener after PdfPane's), else the
    FIFO's head. True ours, False his, None none (his)."""
    if after_ours:
        return deactivations.last_popped(view_id)
    return deactivations.head(view_id)


def saver_after_ours(saver, callbacks, ours_class, vel_class):
    """Has PdfPane's on_deactivated_async run in this dispatch before
    `saver`'s? A ViewEventListener always runs after every EventListener;
    an EventListener by its place in `callbacks`
    (sublime_plugin.all_callbacks['on_deactivated_async']) against the one
    of `ours_class`. Unknown places read False: the FIFO's head, the
    measured order (Default first)."""
    try:
        if vel_class is not None and isinstance(saver, vel_class):
            return True
        mine = theirs = None
        for index, listener in enumerate(callbacks or ()):
            if mine is None and type(listener) is ours_class:
                mine = index
            if theirs is None and listener is saver:
                theirs = index
        if mine is None or theirs is None:
            return False
        return theirs > mine
    except Exception:
        return False


# -- show, pending, absorb, release (design 1.5) -----------------------------

#: The close commands whose hook opens a window's close scope, and whose
#: post hook ends it. prompt_select_workspace is not one (F7).
CLOSE_COMMANDS = ("close", "close_by_index", "close_all", "close_window",
                  "exit")

#: The window commands inside whose hook and post hook a deactivation is a
#: move inside Sublime, to a panel or an overlay (1.5, Call 19).
PANEL_COMMANDS = ("show_panel", "hide_panel", "show_overlay", "hide_overlay")

#: `focus` while a widget has it: an overlay, a panel's input (1.5).
WIDGET = "widget"

#: A record's fields, plain (they are mirrored on the view, 1.5 V9-4).
#: `lost`: a focus-lost record, else explicit (1.5, Call 18).
Record = collections.namedtuple("Record",
                                "view_id buffer_id claim_gen kind lost",
                                defaults=(False,))

SHOWN = "shown"
PENDING = "pending"
ABSORBED = "absorbed"


def record_items(record):
    """A record as the view setting `pdf_pane_ask_pending` keeps it."""
    return [int(record.view_id), int(record.buffer_id),
            int(record.claim_gen), str(record.kind), bool(record.lost)]


def record_of_items(items):
    """record_items' value read back, or None for anything else. A mirror
    of four items (a generation before the record kinds) is explicit."""
    try:
        items = list(items)
        if len(items) == 4:
            items.append(False)
        view_id, buffer_id, claim_gen, kind, lost = items
        return Record(int(view_id), int(buffer_id), int(claim_gen),
                      str(kind), bool(lost))
    except (TypeError, ValueError):
        return None


class Asks:
    """1.5's state, on the UI thread, module-wide.

    `focus` has three values (RJ16d (1)): the real view Sublime activated
    last; WIDGET, while an overlay or a panel has it -- a widget's
    activation, or a deactivation inside a panel or overlay command; None
    at the focused view's other deactivations (v7): a box of Sublime's or
    another plugin's, or another program in front. `scopes`: per window,
    the close commands whose hook came and whose post hook has not (F8: or
    the window's closing). `panels`: the panel and overlay commands whose
    hook came and whose post hook has not. `modals`: the PdfPane modal
    calls out, innermost last, each (about_buffer, reload_ask). `pending`:
    one record per buffer, oldest first, a newer one replacing the older
    (merging)."""

    def __init__(self):
        self.focus = None
        self.widget = None          # the widget's view id, when known
        self.scopes = {}
        self.panels = set()
        self.modals = []
        self.pending = collections.OrderedDict()

    # -- the events ----------------------------------------------------------

    def activated(self, view_id, widget=False):
        if widget:
            self.focus, self.widget = WIDGET, view_id
            return
        self.focus, self.widget = view_id, None
        # A real view has the focus: no panel command is still under way,
        # whatever post hook did not come (a command another package
        # rewrote).
        self.panels.clear()

    def deactivated(self, view_id, widget=False):
        if self.panels:
            # Inside show_panel, hide_panel, show_overlay or hide_overlay:
            # the focus moved inside Sublime, not to a box (Call 19).
            self.focus, self.widget = WIDGET, None
        elif self.focus == view_id:
            self.focus = None
        elif self.focus == WIDGET and widget \
                and self.widget in (None, view_id):
            self.focus, self.widget = None, None

    def close_hook(self, window_id, command):
        if command in CLOSE_COMMANDS:
            self.scopes.setdefault(window_id, set()).add(command)
        if command in PANEL_COMMANDS:
            self.panels.add((window_id, command))

    def close_post(self, window_id, command):
        """True when this ended a scope: a release event."""
        self.panels.discard((window_id, command))
        open_now = self.scopes.get(window_id)
        if not open_now or command not in open_now:
            return False
        open_now.discard(command)
        if not open_now:
            self.scopes.pop(window_id, None)
        return True

    def window_closing(self, window_id):
        self.scopes.pop(window_id, None)

    def modal_out(self):
        return bool(self.modals)

    def enter(self, about_buffer, reload_ask=False):
        self.modals.append((about_buffer, bool(reload_ask)))

    def leave(self):
        if self.modals:
            self.modals.pop()

    def reload_ask_about(self, buffer_id):
        return any(about == buffer_id and reload_ask
                   for about, reload_ask in self.modals)

    # -- a record -----------------------------------------------------------

    def held(self, record, window_id, save_open):
        """Must `record` wait: `focus` None, a focus-lost record while a
        widget has the focus (an explicit one is not held by it), a close
        scope open in its window, a PdfPane modal out, or a save of its
        buffer open (`save_open`)."""
        return (self.focus is None
                or (self.focus == WIDGET and bool(record.lost))
                or bool(self.scopes.get(window_id))
                or self.modal_out()
                or bool(save_open))

    def place(self, record, window_id, save_open):
        """A record of his, at its callback: ABSORBED when a Reload ask
        about its buffer is on screen; PENDING (merged, one per buffer)
        when held; SHOWN otherwise -- the caller shows it."""
        if self.reload_ask_about(record.buffer_id):
            return ABSORBED
        if self.held(record, window_id, save_open):
            self.pending.pop(record.buffer_id, None)
            self.pending[record.buffer_id] = record
            return PENDING
        self.pending.pop(record.buffer_id, None)
        return SHOWN

    def release(self, window_of, save_open, asleep=None):
        """The oldest pending record whose guards hold, taken off the list;
        None when there is none, and always None while a PdfPane modal is
        out (two of ours never stack). `window_of(record)` and
        `save_open(record)` answer for each; `asleep(record)`, when given,
        holds a record whose tab sleeps (#6): it is skipped where it
        stands, for its wake, and the event goes to the next one."""
        if self.modal_out():
            return None
        for buffer_id, record in list(self.pending.items()):
            if asleep is not None and asleep(record):
                continue
            if not self.held(record, window_of(record), save_open(record)):
                del self.pending[buffer_id]
                return record
        return None

    def drop_buffer(self, buffer_id):
        self.pending.pop(buffer_id, None)

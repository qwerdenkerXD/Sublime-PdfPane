"""Find All's list of every match, in the bottom panel or a results tab.

The design is `find-all/design.md` v3.9, with v3.12's status line, the
build's time in the header (C73), the one-tab placement (4.5.2) and the
reserved link column (8.2): the panel 4.1-4.4, writing 0.5,
leaving 0.6, the status 0.3, identity 0.1, a new version of the PDF (his
Q2, section 5), rows 7, links 8; the results tab 4.5 (build step 3b), which
`find_all_results` "tab" opens and the panel's `keep in a tab` moves a list
into (`TabList`, below the panel's `List`).

What reads and what the rows are is the Viewer's (core/viewer.py, its list
driver) and core/listing.py's; this module draws them and answers the
reader. One `List` per window, and one `TabList` per results tab: each is
the Viewer's sink (list_rows, list_status) under its token, its surface --
the panel's window, or the tab's buffer (0.4).

  * **The panel** is `Find All (PdfPane)`, found before it is created (a
    second create_output_panel empties a panel, R2), shown and then focused
    (show_panel alone does not focus, R1).
  * **Writes** never move what is there (0.5): every row ends in "\\n", so
    nothing sits at size(), where the next append goes; each write is
    read-only around one insert, with the undo stack cleared after it, and
    inside a busy flag, because every API insert fires one
    on_selection_modified inside the write (RT3).
  * **The caret** starts on the blank line under the header (U4); a row
    change previews, at most once a tick; Enter, keypad Enter and a
    double-click follow; Escape puts the PDF back and closes; leaving is
    the panel's deactivation or a move of the PDF's viewport that the
    preview did not make (0.6).
  * **The status** is two phantoms, after the header and under the last row
    (0.3), said by listing.status at every edge of reading. What the status
    BAR must say -- Find All's own line, the panel's not-in-front line --
    goes through the list's window as a status message, remembered by
    kind, and is taken down only while it is still ours and young (`post`,
    `clear`; 2.1, 4.3).
  * **Links** are looked up for the rows on screen, one at a time, at the
    Viewers' own poll (8.2, `tick`): no timer of this module's (his rule).
    A found one is text in its row's reserved run, underlined by a region,
    and a double-click on it opens its source (v3.13; pdfpane.py's hook).

UI thread only.

One thing here rests on a platform fact: Row.start and Row.end are
Python code-point offsets, and the outline's region adds them to the
point the row was written at. That holds because Sublime counts a
character outside the BMP (U+1D400's math letters) as ONE point, as
Python does -- measured on the dev rig 2026-12-11 (4215 + 4213; this
arithmetic in a real view landed on the match with 1, 3 and 0 such
letters before it, though in a scratch view, not a drawn outline on a
PDF; docs/VERIFY.md's Answered, 'A match after a math letter').
"""

import html
import os
import re
import sys
import time
import traceback

from . import host as sublime
from . import listing
from . import pdftext
from . import renderer as R
from . import viewer as V

#: The panel's name: the switcher shows it as "Output: Find All (PdfPane)"
#: (R2: a plain pdfpane_matches showed as "Output: Pdfpane Matches").
NAME = "Find All (PdfPane)"
PANEL = "output." + NAME
#: Both forms carry this (Enter, keypad Enter, the double-click hook) ...
SETTING = "pdf_pane_matches"
#: ... and only the panel this: its Escape and the find-key handoff (F2).
PANEL_SETTING = "pdf_pane_matches_panel"
SYNTAX = "PdfPane Matches.sublime-syntax"
#: Phantom colours are var(--...) only, so a scheme switch redraws them in
#: the new scheme's colours (S10, C44).
SOFT = "color(var(--foreground) alpha(0.7))"
#: How far the PDF's viewport may sit from where a preview put it before
#: that is his own scroll (0.6 (b)): a pixel or two of the editor's own
#: rounding is not a move.
MOVED_PX = 2.0
#: One region key per appended batch (M10); their scope, the closest one to
#: the page's own yellow match band (M9, C18).
REGION_PREFIX = "pdfpane_m_"
REGION_SCOPE = "region.yellowish"
HEAD_KEY, FOOT_KEY = "pdfpane_mh", "pdfpane_mf"
#: Every row of a list with a link column is written with this run right
#: after its padded label, in the same write as the row (8.2, v3.12): the
#: column a found link's text takes, 24 characters, and the two spaces
#: after it. The snippet's column is fixed from the start, in any font.
LINK_WIDTH = 24
RESERVED = " " * LINK_WIDTH + "  "
#: A found link is that text, underlined by a region (8.2, v3.13): only the
#: underline drawn, in the link scope -- or, when rule R says the SyncTeX
#: data is another build's (or may be), in a dim one, chosen when the list
#: opens or at its first stale answer (C79, _link_scope). Keys hold up to
#: LINKS_PER_KEY links each (review 10, F1).
LINKS_PREFIX = "pdfpane_l_"
LINKS_PER_KEY = 256
#: At most this many runs are read one by one; more, from one read of the
#: whole text (review 10, F1).
_FEW_RUNS = 8
LINK_SCOPE = "markup.underline.link"
LINK_DIM_SCOPE = "comment"
LINK_FLAGS = (sublime.DRAW_NO_FILL | sublime.DRAW_NO_OUTLINE
              | sublime.DRAW_SOLID_UNDERLINE)
#: A row's page label `p. N` is underlined as a link in every state of the
#: list, live, stale, inert or frozen (his decision 2026-11-16: "a link is a
#: link, whether it works or not"; a follow that cannot land says why): one
#: key per written batch, as the outlines, or LABELS_PER_KEY rows a key when
#: drawn again from the text; never a link key, so a double-click on it
#: follows.
LABEL_PREFIX = "pdfpane_lbl_"
LABELS_PER_KEY = 256
#: What a run says when it holds no link: written as text, the same length
#: as the run, and dimmed by the syntax (a comment scope), not a region.
NO_SOURCE = "no source"
NOT_LOOKED_UP = "not looked up"
LOOKUP_FAILED = "lookup failed"
#: The bound on failed lookups (find-all 8.2, v3.14, v3.15): a row is
#: tried at most twice, never sooner than RETRY_GAP_S after its last
#: failure; FAIL_RUN failures in a row, or FAIL_CAP in all, pause the list
#: until Find All again.
ROW_ATTEMPTS = 2
RETRY_GAP_S = 10.0
FAIL_RUN = 3
FAIL_CAP = 10
#: The source-links line's pause part, by cause, each true for its cause
#: (v3.15, L2). A set synctex_path's two causes are composed when the list
#: pauses, from its trouble entry's short form (R3-7, C6): "setting" (it
#: does not work) and "setting_probe" (it failed); "tool" and "probe" with
#: the setting that gives the PDF's place its synctex (viewer.
#: synctex_setting: design status-report rev 3.1, F-H).
PAUSED = {
    # synctex_path unset, and no synctex found.
    "tool": ("synctex was not found -- install it (TeX Live or MiKTeX) and "
             "restart Sublime, or set %s"),
    "setting": "%s -- " + R.SEE_STATUS,
    "data": "the SyncTeX data is gone -- rebuild, then Find All again",
    # synctex_path unset, and WSL itself could not be asked: true whatever
    # WSL said (the coordinator's call on review 11's F2).
    "probe": ("synctex could not be run (%%s) -- install it or set %s, "
              "then Find All again"),
    # synctex_path unset, and a probe that did not answer (timed out,
    # could not start, WSL's ERROR line).
    "probe_failed": (R.DID_NOT_ANSWER % "synctex"
                     + " (%s) -- Find All again to look again"),
    # synctex_path unset, and a native synctex that could not start or
    # could not work: a retry cannot help (xplat-fix part 2, L.5).
    "probe_broken": "%s -- fix it or set %s, then Find All again",
    "setting_probe": ("%s (%%s) -- " + R.SEE_STATUS
                      + ", then Find All again"),
    "failures": "lookups failed (%s) -- Find All again to retry",
}
#: A row's label, frozen or not: what a run's place is read from.
_LABEL_AT = re.compile(r"p\. (\d+)(?: \(old\))?:")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
           "Oct", "Nov", "Dec")

#: A link's .tex is looked for before it is opened (T21); the probes' one
#: way to say a Windows path "exists" on Linux.
_isfile = os.path.isfile

#: This generation's own package object (PdfPane.core), captured at import:
#: a closed-frozen tab's reopen reaches pdfpane.open_at through it, looked
#: up at the press as viewer.py looks up prompt_password (v3.18, R15).
_package = sys.modules[__package__]

#: window id -> List: one listed panel per window (C2).
_LISTS = {}
#: What a plugin reload carried, until each window's List is rebuilt.
_CARRIED = {}


# -- finding things ------------------------------------------------------

def _window_by_id(window_id):
    for window in sublime.windows():
        if window.id() == window_id:
            return window
    return None


def _view_by_id(view_id):
    for window in sublime.windows():
        for view in window.views(include_transient=True):
            if view.id() == view_id:
                return view
    return None


def list_of(view):
    """The List whose panel or results tab `view` is (a tab's by its
    buffer: a bare Split View clone of it too, C33), or None."""
    if view is None:
        return None
    tab = _TABS.get(view.buffer_id())
    if tab is not None and not tab.retired:
        return tab
    if not view.settings().get(PANEL_SETTING):
        return None
    for lst in _LISTS.values():
        if lst.panel is not None and lst.panel.id() == view.id():
            return lst
    return None


def shown(window):
    """Is the window's list panel the panel shown? (Escape in the PDF tab
    asks the same of all PdfPane's own panels: pdfpane.OWN_PANELS, U13,
    L27.)"""
    try:
        return window is not None and window.active_panel() == PANEL
    except Exception:
        return False


def _assign_syntax(view):
    syntax = _syntax()
    if syntax is not None:
        try:
            view.assign_syntax(syntax)
        except Exception:
            traceback.print_exc()


def _syntax():
    try:
        found = sublime.find_resources(SYNTAX)
    except Exception:
        found = None
    if not found:
        return None
    ours = "/%s/" % __name__.split(".")[0]
    return next((path for path in found if ours in path), found[0])


#: Is a view a selected sheet of its group (C28, C45): viewer.in_sight.
_in_sight = V.in_sight


def _flag_words(flags):
    words = [word for on, word in ((flags.regex, "regex"),
                                   (flags.case, "case"),
                                   (flags.whole_word, "whole word")) if on]
    return "  [%s]" % ", ".join(words) if words else ""


def _when(mtime_ns):
    """`14 Nov 14:02`, the PDF's mtime in the claim the list read (TAB-5,
    C38): the date always, so a label stays true days later."""
    stamp = time.localtime(mtime_ns / 1e9)
    return "%d %s %02d:%02d" % (stamp.tm_mday, _MONTHS[stamp.tm_mon - 1],
                                stamp.tm_hour, stamp.tm_min)


def _one_line(text):
    """A query -- or a file name (review 10, F5) -- as the header's one
    line: a newline shown as \\n, or the header takes two lines and every
    row sits one line below where the caret's row is read (review 3, 6)."""
    return text.replace("\r", "\\r").replace("\n", "\\n")


def _escape(text):
    return html.escape(text, quote=True)


def _link_text(answer):
    """A run's text for `answer` (8.2, P15): `trees.tex:12`, `no source`, or
    `lookup failed` (v3.14), padded to LINK_WIDTH; a longer name cut in the middle so `:line` stays
    (`pgfmanual-…shapes.tex:1234`). With how much of it is the link (0 for
    `no source`)."""
    if answer[0] == "failed":
        return LOOKUP_FAILED.ljust(LINK_WIDTH), 0
    if answer[0] != "source":
        return NO_SOURCE.ljust(LINK_WIDTH), 0
    label = "%s:%d" % (listing._base(answer[1]), answer[2])
    if len(label) > LINK_WIDTH:
        tail = min(LINK_WIDTH - 1,
                   max(LINK_WIDTH // 2, len(":%d" % answer[2]) + 1))
        label = label[:LINK_WIDTH - 1 - tail] + "…" + label[-tail:]
    return label.ljust(LINK_WIDTH), len(label)


def _link_scope(viewer):
    """The scope a new list's link underlines are drawn in (C79): dim when
    rule R's last verdict on the build the rows come from is stale (the
    worker's, Viewer.shown_stale: nothing is read here, on the UI thread);
    a stale first answer dims them too while no link is drawn (_ask); the
    header's note says why at the first stale answer (U15, S6)."""
    if viewer is None or not viewer.has_sidecar():
        return LINK_SCOPE
    return LINK_DIM_SCOPE if viewer.shown_stale() else LINK_SCOPE


def _stale_note(answer):
    """The header's note for a stale answer: its own sentence (rule R's
    verdict at that lookup, never a second one), in Find All's words."""
    said = answer[5] if len(answer) > 5 else ""
    return V.synctex.stale_words(V.synctex.LIST, True,
                                 said or V.synctex.MAY_NOT_BELONG)


def _erase_numbered(view, prefix):
    """Every region key `prefix` 1, 2, ... in `view` erased, up to the first
    that holds none (keys are made in that order and erased together)."""
    batch = 1
    while view.get_regions(prefix + str(batch)):
        view.erase_regions(prefix + str(batch))
        batch += 1


# -- the status bar's transient (4.3, v3.12 finding 8) -----------------------

#: window id -> (kind, when, owner): the status message PdfPane's lists and
#: Find All posted last in that window, through that window.
_TRANSIENTS = {}
#: window id -> the token of the list the last open() showed for it.
_OPENED = {}
# Kinds: the panel's not-in-front line, Find All's "the list is in ...",
# Find All's other lines (the search's own, the empty field's: `note`),
# and the panel's other refusals.
NOT_IN_FRONT = "not-in-front"
FIND_ALL = "find-all"
NOTE = "note"
REFUSED = "refused"
# A closed-frozen tab's `opening <name> at p. N…` while its PDF reopens
# (v3.17, F6): a transient, never a status key.
OPENING = "opening"


def post(window, text, kind, owner=None):
    """`text` on `window`'s status bar -- that window's, never the active
    one (findings 8, 14) -- remembered as `kind`, posted now, for `owner`
    (a list's token)."""
    if window is None:
        return
    sublime.window_status_message(window, text)
    _TRANSIENTS[window.id()] = (kind, _clock(), owner)


def clear(window, kind, owner=None):
    """`window`'s status message taken down, only if the one standing is
    ours: the last posted there, of `kind`, for `owner` when one is named,
    and under host.STATUS_STANDS_S old. Anything else -- another plugin's
    build result, a note that won -- is left alone (P18)."""
    if window is None:
        return
    standing = _TRANSIENTS.get(window.id())
    if standing is None:
        return
    was, when, whose = standing
    if was != kind or (owner is not None and whose != owner) \
            or _clock() - when >= sublime.STATUS_STANDS_S:
        return
    del _TRANSIENTS[window.id()]
    sublime.window_status_message(window, "")


def listed_by(window):
    """The token of the list the last open() in `window` showed, or None:
    what findui records a Find All line for (2.1)."""
    return _OPENED.get(window.id()) if window is not None else None


def _listed_line(lst):
    """Find All's own line (2.1, v3.10 B7): where the list is, which is
    true in every state the list can be in."""
    where = "in its tab" if isinstance(lst, TabList) else "in the panel below"
    return 'PdfPane: Find All "%s" -- the list is %s' % (
        _one_line(lst.identity.query), where)


# -- opening ---------------------------------------------------------------

def open(window, view, viewer):
    """Find All: list the live search of `viewer` in `window`'s panel,
    asked from `view` (the PDF tab or a clone of it) -- or, with
    `find_all_results` "tab", in a results tab (_open_tab, 4.5). Returns
    the line Find says: where the list is when one is shown (2.1, B7: it
    replaces Sublime's own `Found N matches`, which counts the decoys), and
    `listed_by(window)` is then that list's token; else why nothing is
    listed. The caller has already checked that the live search is the find
    field's (U14).

    The same list again (0.1) is shown and focused and reads nothing more
    when it is finished; one stopped for a reason that is not final goes on
    from its frontier, its rows kept (L18, 4.5.2). Anything else replaces
    the window's list (0.4)."""
    _OPENED.pop(window.id(), None)
    if _form() == "tab":
        return _open_tab(window, view, viewer)
    held = _LISTS.get(window.id())
    session = viewer.search
    if held is not None and session is not None:
        ident = held.identity
        if (held.stale or held.inert) and ident.buffer == viewer.buffer_id() \
                and ident.query == session.query \
                and ident.flags == session.flags:
            # A panel of an older version: re-listed, its caret kept (T8b).
            # Asked from the PDF: its not-in-front note goes now if it is in
            # sight, as again() does (review 5, N-b).
            held.pdf_view_id = view.id()
            held.stale, held.inert = True, False
            held._front_seen()
            held.show()
            return _shown(window, held)
        if held.same(viewer, session.query, session.flags):
            return _shown(window, held, held.again(view, viewer))
    lst = List(window, view, viewer)
    sub, line = viewer.list_open(lst.token, lst)
    if sub is None:
        lst.retired = True
        return line
    if held is not None:
        held.retire(destroy=False)
    lst.sub = sub
    _LISTS[window.id()] = lst
    lst.draw()
    lst.show()
    return _shown(window, lst)


def _shown(window, lst, refused=""):
    """What open() returns once `lst` was asked to show: its line, the list
    recorded as the one shown in `window` -- or `refused`, the line of a
    resume that could not start (again())."""
    if refused or lst.retired:
        return refused
    _OPENED[window.id()] = lst.token
    return _listed_line(lst)


class List(listing.Holder):
    """One window's panel list: the Viewer's sink, the panel's text, its
    phantoms and outlines, the reader's anchor. Its identity is the one
    slot `identity` (0.1): made by the Viewer's list_open (a new list, a
    re-list) or by `carried`, moved only by `move_identity`, and read by
    everything here, its subscription included."""

    FIRST_ROW_LINE = 2          # the header, a blank line, then the rows
    #: The last status that was not a gone one (CHANGED, CLOSED): the
    #: facts a frozen tab keeps (TAB-3).
    last_status = None

    def __init__(self, window, view, viewer):
        self.window = window
        self.window_id = window.id()
        self.token = "panel:%d" % self.window_id
        self.panel = None
        self.pdf_view_id = view.id()
        self.n_pages = viewer.n_pages()
        self.width = len("p. %d:" % max(1, self.n_pages))
        # A link column (8.3: none with no sidecar, C14): every row then
        # carries the reserved run (8.2) -- with the tool absent too, whose
        # pause part says so (v3.15, L7); its links' scope is chosen now
        # (C79).
        self.reserved = viewer.has_sidecar()
        self.link_scope = _link_scope(viewer)
        self.sub = None
        self.rows = []
        self.starts = []            # the point each row's line starts at
        self.batches = 0
        self.status = None
        self.queued = []            # rows and statuses before the draw
        self.drawn = False
        self.retired = False
        self.busy = False
        # The reader's anchor (4.4) and the preview since it.
        self.anchor = None
        self.previewed = False
        self.preview_at = None      # the PDF view's viewport after it
        self.preview_view_id = None  # the view it scrolled
        self.last_row = None
        self.armed = False
        # Q2: rows of a version no longer on screen.
        self.stale = False          # hidden at the change: re-listed on show
        self.inert = False          # no session to re-list with
        self.keep = None            # (page, ordinal) the caret goes back to
        # Links (8).
        self.head_id = None
        self.foot_id = None
        self.link_keys = {}         # row index -> its underline's region key
        self.link_batches = 0
        self.sources = {}           # row index -> ("source", ...)/("none", why)
        self.waiting = set()        # rows on screen waiting for a lookup
        self.asked = None           # the row in flight
        self.asked_under = None     # (Viewer, doc_gen) it was asked under
        self.notes = {}             # header notes: "stale"
        self.told = set()           # failure reasons said on the console
        self._fresh_counts()
        self.claimed = None         # the reads state the ends were said in
        self.front_note = None      # the not-in-front line: header and foot
        self.header = ""
        self.generation = 0         # bumped by _reset: late answers check it

    # -- identity

    @property
    def buffer_id(self):
        """The PDF's buffer, from the slot."""
        return self.identity.buffer

    def move_identity(self, **changes):
        """listing.Holder's one mover; a drawn header then names the PDF
        as it is called now (the path mover: a rename, Save As, a case
        adopt)."""
        listing.Holder.move_identity(self, **changes)
        if "path" in changes and self.drawn and not self.retired:
            self._retitle()

    def _title(self):
        ident = self.identity
        return 'Find All  "%s"  in %s%s' % (
            _one_line(ident.query), _one_line(os.path.basename(ident.path)),
            _flag_words(ident.flags))

    def _retitle(self):
        """The header line rewritten in place: every point after it moves by
        the difference, which Sublime does for the outlines, the phantoms
        and the caret, and this does for the rows' starts."""
        header = self._title()
        if header == self.header or self.panel is None:
            return
        delta = len(header) - len(self.header)
        self._write(header, span=(0, len(self.header)))
        self.header = header
        self.starts = [start + delta for start in self.starts]
        self._say()

    def same(self, viewer, query, flags):
        """0.1's "the same list": rows valid, the same buffer (the same
        PDF), query and flags."""
        return listing.same_list(self.identity, viewer.buffer_id(),
                                 viewer.claim, query, flags)

    def again(self, view, viewer):
        """Find All for the same list (L18, 0.1): shown and focused; one
        stopped for a reason that is not final continues from its frontier
        with its rows (C41, C42); a finished one reads nothing, and under a
        new session of the same query becomes live on it. Its failed
        lookups are asked again (v3.15, L4)."""
        self.pdf_view_id = view.id()
        self._retry_all()
        # Asked from the PDF: the note goes if it is in sight. The view's
        # activation has usually taken it already; kept so a Find All never
        # shows a stale note until the next poll (review 4, N1).
        self._front_seen()
        sub = self.sub
        state = self.status.state if self.status is not None else None
        finished = state in (listing.DONE, listing.CAPPED)
        if finished and not viewer.list_live(self.token):
            # A new session of the same query: live on it, nothing read
            # (review 3, 2).
            viewer.list_rebind(self.token)
        if not finished and not viewer.list_live(self.token):
            frontier = sub.frontier if sub is not None else 0
            count = sub.count if sub is not None else len(self.rows)
            pages = sub.pages if sub is not None else 0
            if sub is None and self.status is not None:
                frontier, count, pages = (self.status.frontier,
                                          self.status.count,
                                          self.status.pages)
            new, line = viewer.list_open(self.token, self,
                                         resume=(frontier, count, pages))
            if new is None:
                return line
            self.sub = new
        self.show()
        return ""

    def pdf_view(self):
        """The view the list was asked from, while it is open."""
        view = _view_by_id(self.pdf_view_id)
        return view

    def viewer(self):
        view = self.pdf_view()
        return V.viewer_of(view) if view is not None else None

    def live_viewer(self):
        """(view, viewer, place): the first view of the PDF's buffer that
        is in sight -- the one the list was asked from first, then its
        clones in any window -- else the one it was asked from. A clone's
        Viewer is its buffer's (RT1 C1, C2). The panel's too since review
        F4: Enter on a hidden tab beside its own clone in sight follows in
        the clone, and nothing joins the selection."""
        candidates = []
        first = self.pdf_view()
        if first is not None:
            candidates.append(first)
        buffer = self.identity.buffer if self.identity is not None else None
        seen = {view.id() for view in candidates}
        for window in self._sight_windows():
            for view in window.views():
                if view.id() not in seen and view.id() not in V.CLOSED \
                        and view.buffer_id() == buffer:
                    seen.add(view.id())
                    candidates.append(view)
        chosen = next((view for view in candidates if _in_sight(view)),
                      candidates[0] if candidates else None)
        viewer = V.viewer_of(chosen) if chosen is not None else None
        if viewer is None or not viewer.layout:
            return chosen, None, None
        return chosen, viewer, viewer.place(chosen)

    def _sight_windows(self):
        """Where live_viewer looks for a view of the PDF in sight: the
        panel's own window only -- Enter in one window's panel never follows
        into another window's clone (review R4)."""
        return [self.window] if self.window is not None else []

    # -- the panel

    def find_panel(self):
        panel = self.window.find_output_panel(NAME)
        if panel is None:
            panel = self.window.create_output_panel(NAME)
        return panel

    def draw(self):
        """The panel cleared of whatever list was there (L30) and this one's
        header written; what arrived before it, flushed."""
        self._prepare()
        panel = self.panel
        _clear(panel)
        self.header = self._title()
        self._write(self.header + "\n\n", clear=True)
        self._caret(len(self.header) + 1)
        self.drawn = True
        queued, self.queued = self.queued, []
        for kind, item in queued:
            if kind == "rows":
                self.list_rows(item)
            else:
                self.list_status(item)
        if self.status is None:
            self._say()

    def _prepare(self):
        """The panel found or made, and dressed: its settings, its syntax."""
        panel = self.find_panel()
        self.panel = panel
        settings = panel.settings()
        for key, value in (("gutter", False), ("line_numbers", False),
                           ("word_wrap", False), ("scroll_past_end", False),
                           ("draw_white_space", "none"),
                           (SETTING, True), (PANEL_SETTING, True)):
            settings.set(key, value)
        _assign_syntax(panel)

    def show(self):
        """Shown, and the keyboard in it (R1: show_panel does not focus)."""
        panel = self.panel or self.find_panel()
        self.panel = panel
        self.window.run_command("show_panel", {"panel": PANEL})
        self.window.focus_view(panel)
        if self.stale:
            self.relist()

    def _write(self, text, clear=False, span=None, points=None, edits=None):
        """One write (0.5): read-only around it, the undo stack cleared,
        and inside the busy flag, which the write's own selection event
        meets (RT3). With `points`, a results tab's freeze: `text` inserted
        at each of them, in one command (C47). With `edits`, [begin, end,
        text] replaces of the same length: link runs (8.2)."""
        panel = self.panel
        self.busy = True
        try:
            panel.set_read_only(False)
            if points is not None:
                panel.run_command("pdf_pane_matches_freeze",
                                  {"points": points, "text": text})
                return
            args = {"text": text, "clear": clear}
            if span is not None:
                args["span"] = list(span)
            if edits is not None:
                args["edits"] = edits
            panel.run_command("pdf_pane_matches_write", args)
        finally:
            panel.set_read_only(True)
            try:
                panel.clear_undo_stack()
            except Exception:
                pass
            self.busy = False

    def _caret(self, point):
        """The caret put at `point`: an API caret move fires no selection
        event (RT3), and the busy flag holds anyway."""
        self.busy = True
        try:
            selection = self.panel.sel()
            selection.clear()
            selection.add(sublime.Region(point))
        finally:
            self.busy = False

    # -- the Viewer's sink

    def list_rows(self, rows):
        if self.retired:
            return
        if not self.drawn:
            self.queued.append(("rows", rows))
            return
        panel = self.panel
        at = panel.size()
        regions = []
        labels = []
        lines = []
        reserved = RESERVED if self.reserved else ""
        for row in rows:
            page = "p. %d" % (row.page + 1)
            label = (page + ":").ljust(self.width) + "  " + reserved
            line = label + row.text + "\n"
            self.starts.append(at)
            regions.append(sublime.Region(at + len(label) + row.start,
                                          at + len(label) + row.end))
            labels.append(sublime.Region(at, at + len(page)))
            lines.append(line)
            at += len(line)
        self.rows.extend(rows)
        self._write("".join(lines))
        self.batches += 1
        self._add_regions(REGION_PREFIX + str(self.batches), regions)
        # The page label's underline, with the rows in the same write's
        # batch (v3.16 B, 8.2): `p. N` only, the link's scope and flags.
        self._add_regions(LABEL_PREFIX + str(self.batches), labels,
                          LINK_SCOPE, LINK_FLAGS)
        self._foot()
        if self.keep is not None:
            self._restore_caret()

    def _add_regions(self, key, regions, scope=REGION_SCOPE,
                     flags=sublime.DRAW_NO_FILL):
        """One batch's regions -- outlines (M10), or a write's underlines --
        on every view that carries the list's regions."""
        for view in self._region_views():
            view.add_regions(key, regions, scope, "", flags)

    def list_status(self, status):
        if self.retired:
            return
        if not self.drawn:
            self.queued.append(("status", status))
            return
        if sublime.retired:
            return                  # the generation stops; matches carries
        if status.state in listing.GONE:
            self.sub = None
            self.status = status
            self._gone(status.state)
            return
        self.status = self.last_status = status
        self.claimed = self._reads_now()
        self._say()
        self._said()

    def _gone(self, cause):
        """The rows no longer describe an open PDF (his Q2): the panel is
        re-listed when the PDF CHANGED, and destroyed when it CLOSED."""
        if cause == listing.CHANGED:
            self._changed()
        else:
            self.retire(destroy=True)

    def _said(self):
        """After every status: where a form keeps its state (a tab's view
        setting, 4.5.4). The panel keeps none."""

    # -- the status phantoms (0.3)

    def _head_text(self):
        """The header's state phantom: `source links: from the build of …`
        first (C73, finding 17), the state and its notes, and the
        not-in-front line, composed here so every re-say keeps it (P11)."""
        status = self.status
        if self.inert:
            state = "the PDF changed"
        elif self.stale:
            state = "the PDF changed -- listed again when shown"
        elif status is None:
            state = listing.READING
        else:
            state = status.header
        front = "" if self.front_note is None else " -- " + self.front_note
        return "— %s%s%s%s" % (self._links_first(), state, self._notes_text(),
                               front)

    def _links_first(self):
        """`source links: from the build of 14 Nov 14:02 -- `, or "" (C73,
        8.3): the build the found links come from, said outside `claimed`
        (a found link opens in every reads state, TAB-6), for a list with
        a link column and a build's time (I18: none with no claim); and
        why lookups are paused, when they are (v3.15)."""
        if not self._has_links():
            return ""
        built = self.identity.built if self.identity is not None else None
        parts = []
        if built is not None and self._dated():
            parts.append("from the build of %s%s" % (_when(built),
                                                     self._links_later()))
        if self.pause is not None:
            parts.append(self._pause_text())
        if not parts:
            return ""
        # One composed line (v3.15, L2, L16): the build part, then the
        # pause part, each only when it applies.
        return "source links: %s -- " % "; ".join(parts)

    def _pause_text(self):
        """The pause's text: the one kept when it paused, its reason put in
        where it carries one."""
        _cause, reason = self.pause
        text = self.pause_said
        return text % reason if "%s" in text else text

    def _links_later(self):
        """`; new ones after a Reload` while the PDF's newer version is
        declined: rows waiting for a link stay blank till then (8.3,
        v3.13)."""
        viewer = self.viewer()
        declined = viewer is not None and viewer.reading_state() == "changed"
        return "; new ones after a Reload" if declined else ""

    def _has_links(self):
        """A link column (a sidecar, v3.15), or a link found."""
        return self.reserved or any(
            answer[0] == "source" for answer in self.sources.values())

    def _dated(self):
        """Is the links' build said: outside `claimed` (C27, C73), and on a
        stale or inert panel, whose links open lines of the build its rows
        were read from (S7, since c5640d6), as a frozen tab's do."""
        return self.stale or self.inert or not self._claimed_now()

    def _reads_now(self):
        """The PDF's reads state (None: claimed), or "gone" with no
        Viewer: what the header and foot's links line depends on."""
        viewer = self.viewer()
        return viewer.reading_state() if viewer is not None else "gone"

    def _reads_follow(self):
        """A reads state that changed under a list that says no new status
        (a finished one): the header and the foot said again, for their
        `source links: from the build of …` (T18). No link text or region
        is written: a link never changes with the state (C73, P14)."""
        now = self._reads_now()
        if now != self.claimed:
            self.claimed = now
            self._say()

    def _claimed_now(self):
        viewer = self.viewer()
        return viewer is not None and viewer.reading_state() is None

    def _notes_text(self):
        return "".join(self.notes[key] for key in ("stale",)
                       if key in self.notes)

    def _header_links(self):
        """The panel's `keep in a tab` (Q6, 4.5.1): its list moved into a
        results tab, nothing read again. Its colour is minihtml's own link
        colour (S10)."""
        return ('&nbsp;&nbsp;<a href="keep" title="this list in a tab of its '
                'own, beside the PDF">keep in a tab</a>')

    def _foot_text(self):
        if self.inert:
            return self._links_first() + (
                'the PDF changed -- these rows are the version read '
                'before; search "%s" and Find All again to list the '
                'current one' % self.identity.query)
        if self.stale:
            return self._links_first() + (
                "the PDF changed -- these rows are the version read "
                "before; they are listed again when this panel is shown")
        if self.status is None:
            return self._links_first() + listing.READING
        return self._links_first() + self.status.line

    def _say(self):
        panel = self.panel
        if panel is None:
            return
        if self.head_id is not None:
            panel.erase_phantom_by_id(self.head_id)
        self.head_id = panel.add_phantom(
            HEAD_KEY, sublime.Region(len(self.header)),
            '<body id="pdfpane-matches-head"><span style="color: %s">'
            '&nbsp;&nbsp;%s</span>%s</body>' % (
                SOFT, _escape(self._head_text()), self._header_links()),
            sublime.LAYOUT_INLINE,
            sublime._live(self.navigate, lambda *_a: sublime.say_late()))
        self._foot()

    def _foot(self):
        panel = self.panel
        if self.foot_id is not None:
            panel.erase_phantom_by_id(self.foot_id)
        note = "" if self.front_note is None else \
            "<br>" + _escape(self.front_note)
        self.foot_id = panel.add_phantom(
            FOOT_KEY, sublime.Region(panel.size()),
            '<body id="pdfpane-matches-foot"><span style="color: %s">%s%s'
            '</span></body>' % (SOFT, _escape(self._foot_text()), note),
            sublime.LAYOUT_BLOCK)

    def _front_seen(self):
        """The not-in-front note goes once the PDF is in sight again, by
        whatever means (review 4, N1), at each of three arms: a view's
        activation -- his click on its tab, Ctrl+Tab (`activated`; row
        R4-1); the Viewers' poll, for a PDF uncovered with no activation,
        say the covering tab closed in an unfocused group (`tick`; row
        N-a); and a Find All from it, on the same list (`again`) or on a
        stale or inert one (`open`) (rows R4-1, N-b)."""
        if self.front_note is not None and _in_sight(self.pdf_view()):
            self._front(None)

    def _front(self, note):
        """The not-in-front line in the header and the foot (section 1,
        4.3): the status bar shows the PDF tab's key only while that tab is
        the window's active view, and a tab covering it is not (review 3,
        3). None takes it down; on that set -> None edge, the one place
        every arm passes (Enter's follow, a click on the PDF's tab or
        ctrl+Tab, the poll), the list's own status message goes too, if it
        is still the one standing (finding 8, P4)."""
        if note != self.front_note:
            was, self.front_note = self.front_note, note
            if note is None and was is not None:
                clear(self.window, NOT_IN_FRONT, self.token)
            self._say()

    def _line(self, text, press=False):
        """A one-shot line on the PDF tab's own find key (C25, L29); nothing
        is set on the panel view (R3: never shown). The bar shows that key
        only while one of the PDF's live places is its window's active view,
        so a line answering the reader's own press (`press`: follow's
        refusal, "keep in a tab" with no PDF, a gone source) is also posted
        as the list's own status message in the list's window where the key
        is unseen (072, v13-F1), decided once, as it is said. The re-list's
        "nothing to list" is no press: it stays on the key alone."""
        viewer = self.viewer()
        if viewer is not None:
            viewer.set_find_status(text)
            if press and self.window is not None \
                    and not V.shows_keys_of(self.window, viewer):
                post(self.window, text, REFUSED, self.token)
        else:
            sublime.status_message(text)

    # -- the caret: preview (4.3, 4.4)

    def _caret_view(self):
        """The view whose caret says the row: the panel's one view."""
        return self.panel

    def row_at_caret(self):
        """The row of sel()[-1].b, or None on the header and the blank
        line (M14: several carets, the last one's)."""
        view = self._caret_view()
        if view is None:
            return None
        selection = view.sel()
        if not len(selection):
            return None
        line = view.rowcol(selection[-1].b)[0]
        index = line - self.FIRST_ROW_LINE
        return index if 0 <= index < len(self.rows) else None

    def selection_moved(self, view=None):
        """on_selection_modified in `view`: a preview once a tick, of the
        row the caret is on now, when that row changed. Events inside the
        list's own writes are not his (busy)."""
        if self.busy or self.retired:
            return
        if not self.armed:
            self.armed = True
            sublime.set_timeout(self._caret_tick, 0)

    def _caret_tick(self):
        self.armed = False
        if self.retired or self.panel is None:
            return
        index = self.row_at_caret()
        if index == self.last_row:
            return
        self.last_row = index
        # His own row change: a re-list's caret restore still owed would
        # undo it (review 3, 4).
        self.keep = None
        if index is not None:
            self.preview(index)

    def _take_anchor(self, viewer, place):
        """Where the reader was before he moved in the list (4.4)."""
        session = viewer.search
        live = viewer.list_live(self.token)
        self.anchor = {
            "place": place, "position": place.reader_position(),
            "anchor": place.reader_anchor(), "viewer": viewer,
            "doc_gen": viewer.doc_gen, "session": session if live else None,
            "cursor": session.cursor if live and session is not None
            else None}
        self.previewed = False

    def _usable(self):
        """None when the rows may preview and follow, else why not."""
        if self.inert or self.stale:
            return ("PdfPane: the PDF changed since this list read it -- "
                    'search "%s" and Find All again' % self.identity.query) \
                if self.inert else ("PdfPane: the PDF changed -- the list "
                                    "is listed again now it is shown")
        return None

    def _refused(self, text):
        """A move the panel's rows refuse: the list's own status message,
        in its own window, which is the place seen (finding 11)."""
        post(self.window, text, REFUSED, self.token)

    def _not_ready(self):
        """The PDF not laid out (a reload in progress): said, not silent
        (finding 11)."""
        self._refused("PdfPane: %s is not ready yet"
                      % os.path.basename(self.identity.path))

    def preview(self, index):
        why = self._usable()
        if why is not None:
            self._refused(why)
            return
        view, viewer, place = self.live_viewer()
        if place is None:
            if V.asleep_of(view) is not None:
                # W5 (#6, AS-3): an asleep PDF is not in front, and Enter
                # brings it -- which is then true.
                self._not_in_sight()
                return
            self._not_ready()
            return
        if not _in_sight(view):
            # A view not in sight is never scrolled (C28): L13.
            self._not_in_sight()
            return
        self._sight_ok()
        if self.anchor is None or self.anchor["viewer"] is not viewer \
                or self.anchor["place"] is not place \
                or self.anchor["doc_gen"] != viewer.doc_gen:
            self._take_anchor(viewer, place)
        viewer.preview_hit(place, self.token, self.rows[index])
        self.previewed = True
        self.preview_view_id = view.id()
        # Where the reader is, not the view (C1): a preview into a PDF
        # Sublime has not laid out yet is parked, the view at its top.
        self.preview_at = place.reader_position()

    def _not_in_sight(self):
        """A caret move whose PDF is not in sight (L13, 4.3): the line as
        the list's status message, at every refused move, and in the
        header and the foot. No `pdfpane_find` key: the covered PDF's bar
        shows it only once the PDF is in front, when it is false (finding
        1, P17)."""
        line = ("PdfPane: %s is not in front -- Enter brings it"
                % os.path.basename(self.identity.path))
        post(self.window, line, NOT_IN_FRONT, self.token)
        self._front(line[len("PdfPane: "):])

    def _sight_ok(self):
        """A preview that works: the not-in-front note goes."""
        self._front(None)

    def follow(self):
        """Enter, keypad Enter, a double-click (4.4): Back returns to the
        anchor, the PDF gets the keyboard on the match."""
        index = self.row_at_caret()
        if index is None:
            return
        why = self._usable()
        if why is not None:
            self._line(why, press=True)
            return
        view, viewer, place = self.live_viewer()
        if place is None:
            if V.asleep_of(view) is not None:
                # W5 (#6, AS-3): an asleep PDF takes the open route (W3):
                # woken, brought forward, and landed on the row -- never
                # "not ready yet", which nothing would make true.
                self._open_asleep(view, self.rows[index])
                return
            # Mid-reload, no layout: said, as a preview says it (the README's
            # "where it cannot, it says why"; the coordinator's call).
            self._not_ready()
            return
        if not _in_sight(view):
            window = view.window()
            if window is not None:
                # Brought forward (L13), beside what is selected (084).
                V.focus_keeping_selection(window, view)
        if self.anchor is None or self.anchor["viewer"] is not viewer \
                or self.anchor["doc_gen"] != viewer.doc_gen:
            self._take_anchor(viewer, place)    # TAB-8
        anchor, self.anchor = self.anchor, None
        self.previewed = False
        self._front(None)
        place.push_history(anchor["anchor"])
        viewer.follow_hit(place, self.token, self.rows[index],
                          self.identity.query)
        self.last_row = index
        place.take_focus()

    # -- an open owed a landing on a row (4.5.4; W5 of #6)

    # The landing owed by the latest open, (token, row, window), or None;
    # each open's token. The view the latest open was pressed in (the tab
    # or a clone): a late landing takes the keyboard only from it or from
    # the PDF (RC-1).
    pending = None
    opens = 0
    pressed_from = None

    def _open_asleep(self, view, row):
        """W5 (#6, AS-3): Enter on a row whose PDF is asleep opens it
        through pdfpane.open_at, as a closed PDF's frozen row does -- the
        wake, the focus, the load, then the landing on the row
        (_reopened)."""
        open_at = getattr(getattr(_package, "pdfpane", None), "open_at",
                          None)
        window = view.window() or self.window
        if open_at is None or window is None:
            return
        self.pressed_from = self.panel.id() if self.panel is not None \
            else None
        # Brought forward as Enter brings a loaded PDF that is not in sight
        # (focus_keeping_selection, no join of one sheet): only the closed
        # PDF's reopen joins the pressing tab's selection (R5).
        self._open_if_read(open_at, window, self.identity.path, row,
                           join=False)

    def _open_if_read(self, open_at, window, path, row, join=True):
        """The open (_open) only while the file is the version the list
        read (C88); else the true line (Z15)."""
        name = os.path.basename(path)
        disk = V.file_state(path)
        if listing.rows_valid(self.identity, disk):
            self._open(open_at, window, path, row, join)
        elif disk is None:
            self._refuse(window, "PdfPane: %s is no longer at %s"
                         % (name, path))
        else:
            self._refuse(window, "PdfPane: %s changed on disk since this "
                         "list read it -- open it and Find All again"
                         % name)

    def _open(self, open_at, window, path, row, join=True):
        """The open (4.5.4): a fresh token owed the landing, the transient
        said, then open_at with the flag that adds the PDF to the group's
        selection (R5) -- `join`, False for W5's asleep PDF, brought
        forward as a loaded one is."""
        self.opens += 1
        token = self.opens
        self.pending = (token, row, window)
        self._opening(window, os.path.basename(path), row)
        open_at(window, path, on_ready=lambda: self._reopened(token),
                add_to_selection=join)

    def _opening(self, window, name, row):
        post(window, "PdfPane: opening %s at p. %d…" % (name, row.page + 1),
             OPENING, self.token)

    def _refuse(self, window, text):
        """A reopen's line, on the pressing window's bar (the list's own
        status message, as `_refused`), replacing `opening …`."""
        post(window, text, REFUSED, self.token)

    def _reopened(self, token):
        """open_at's on_ready for the open `token` (4.5.4, in order): a
        token no longer owed does nothing (R3); a laid-out Viewer of the
        version read, or `opening …` cleared and the true line; then Back
        pushed and the landing (_landed).

        The landing is the Viewer's own rule (fresh-open landings, design
        3, 3): into a view Sublime has not laid out whole yet (the rig's
        R-1: a long PDF's view measures a fraction of its height at the
        load's on_ready, and a scroll then is clamped there) the place
        parks it, `opening …` stands, and the poll lands it at the first
        reading that qualifies, however long that takes -- then _landed.
        A press in the wait opens again and its landing replaces this one
        (R3); a close takes the place and its landing with it (W4)."""
        pending = self.pending
        if self.retired or pending is None or pending[0] != token:
            return
        _token, row, window = pending
        path = self.identity.path
        name = os.path.basename(path)
        found = V.find_view(window, path)
        viewer = V.viewer_of(found) if found is not None else None
        place = viewer.place(found) if viewer is not None \
            and viewer.layout and viewer.claim is not None else None
        if place is None or not listing.rows_valid(self.identity,
                                                   viewer.claim):
            self.pending = None
            clear(window, OPENING, self.token)
            if place is None and found is not None \
                    and (viewer is None or found.get_status("pdfpane_err")) \
                    and V.say_own_line(found):
                # Its load failed, or it is locked or kept (V-1, F1): the
                # tab's own line says why and what to do -- never "not
                # ready yet", which waiting would not make true. As the
                # Enter on a kept tab (C102) and the forward search say.
                pass
            elif place is None:
                self._refuse(window, "PdfPane: %s is not ready yet" % name)
            else:
                self._refuse(window, "PdfPane: %s changed on disk while it "
                             "was opening -- the match is not marked" % name)
            return
        place.push_history(place.reader_anchor())
        self.pending = None

        def landed():
            self._landed(token, window, found, place, row)
        if place._waits():
            place._scroll_to(viewer._match_position(
                place, row.page, row.width_pt, row.rects), then=landed)
        else:
            landed()                    # laid out: master's landing, now

    def _landed(self, token, window, found, place, row):
        """The reopen's landing, once the view is a reading of the pages
        (4.5.4): `opening …` goes; a claim changed in the wait says so and
        marks nothing; otherwise the existing non-live follow_hit (band,
        scroll, no cursor, no search, C90) -- with no search in the PDF its
        half that draws (preview_hit) and this landing's own line instead
        of follow_hit's "the search was cleared", which is never written
        (F3, R14) -- and the keyboard in the PDF, its selection kept. The tab stays frozen (C86). Nothing
        for a token a later press superseded (R3)."""
        if self.retired or token != self.opens:
            return
        clear(window, OPENING, self.token)
        viewer = place.viewer
        name = os.path.basename(self.identity.path)
        if not listing.rows_valid(self.identity, viewer.claim):
            self._refuse(window, "PdfPane: %s changed on disk while it was "
                         "opening -- the match is not marked" % name)
            return
        query = self.identity.query
        if viewer.search is None:
            # No search in the PDF: the row's band and scroll (follow_hit's
            # non-live half) and this landing's own line, never follow_hit's
            # "the search was cleared" first -- nothing was cleared (attack
            # v316 F3; the rig saw both lines in turn on fig, 50c402a).
            viewer.preview_hit(place, self.token, row)
            viewer.set_find_status('PdfPane: "%s" (the list) -- page %d'
                                   % (query, row.page + 1))
        else:
            viewer.follow_hit(place, self.token, row, query)
        # The keyboard, only if it is still where he pressed or in the PDF
        # (the rig's RC-1: a landing seconds late took it from a tab he had
        # moved to meanwhile).
        active = window.active_view()
        if active is None or active.id() in (self.pressed_from, found.id()):
            place.take_focus()

    def escape(self):
        """Escape in the list (4.4, U6): it always closes; it puts the PDF
        back only into the same Viewer and version it left."""
        anchor, self.anchor = self.anchor, None
        previewed, self.previewed = self.previewed, False
        view, viewer, place = self.live_viewer()
        if anchor is not None and previewed and viewer is not None \
                and anchor["viewer"] is viewer \
                and anchor["doc_gen"] == viewer.doc_gen:
            anchor["place"].put_back(anchor["position"])
            viewer.preview_put_back(self.token, anchor["session"],
                                    anchor["cursor"])
        self.window.run_command("hide_panel", {"panel": PANEL})
        if view is not None and _in_sight(view):
            self.window.focus_view(view)

    def deactivated(self):
        """The list's view lost the keyboard: leaving (0.6 (a))."""
        self.leaving()

    def leaving(self):
        """0.6: the panel's deactivation, or a move of the PDF's viewport
        that no preview made. A preview since the anchor goes on Back, its
        band stays, the anchor is dropped."""
        anchor, self.anchor = self.anchor, None
        previewed, self.previewed = self.previewed, False
        if anchor is None or not previewed:
            return
        viewer = anchor["viewer"]
        if viewer is not self.viewer() or anchor["doc_gen"] != viewer.doc_gen:
            return                  # its pixels are an older layout's
        anchor["place"].push_history(anchor["anchor"])

    # -- a new version of the PDF (his Q2, section 5)

    def _changed(self):
        """The rows no longer describe the file on screen: re-listed now
        while the panel is shown, else at its next showing (C26). Until
        then the rows preview and follow nothing (U16), and their found
        links stay underlined and open the source stored for them (S7, his
        decision 2026-11-17: "same behavior for both" as the page labels):
        no region call, no text written (P14)."""
        self.anchor = None
        self.previewed = False
        if shown(self.window):
            self.relist()
        else:
            self.stale = True
            self._say()

    def relist(self):
        """Read again on the version now open, the caret kept on its row's
        page and ordinal there, or the next row after (L9, T8b). Only with
        the list's own search still the live one: a re-list starts no
        search (0.2); without it the rows go inert and say how to list."""
        view, viewer, place = self.live_viewer()
        self.stale = False
        session = viewer.search if viewer is not None else None
        if session is None or session.query != self.identity.query \
                or session.flags != self.identity.flags:
            self.inert = True
            self._say()             # its links kept, as a stale panel's (S7)
            return
        index = self.row_at_caret()
        self.keep = (self.rows[index].page, self.rows[index].ordinal) \
            if index is not None else None
        self.n_pages = viewer.n_pages()
        self.width = len("p. %d:" % max(1, self.n_pages))
        self.reserved = viewer.has_sidecar()
        self.link_scope = _link_scope(viewer)
        self._reset()
        self.drawn = False
        self.status = None
        sub, line = viewer.list_open(self.token, self)
        if sub is None:
            self.drawn = True
            self.inert = True
            self._say()
            self._line(line)
            return
        self.sub = sub
        self.draw()

    def _restore_caret(self):
        """After a re-list's rows arrive: the caret on the row of the same
        page and ordinal, else the first row after it. An API caret move:
        no preview (L3e), and the next row change previews afresh."""
        page, ordinal = self.keep
        for index, row in enumerate(self.rows):
            if (row.page, row.ordinal) >= (page, ordinal):
                self.keep = None
                self._caret(self.starts[index])
                return
        if self.status is not None and self.status.state in (
                listing.DONE, listing.CAPPED):
            self.keep = None

    def _reset(self):
        """Everything this list drew, erased by id and by key (L30)."""
        panel = self.panel
        if panel is None:
            return
        for phantom_id in (self.head_id, self.foot_id):
            if phantom_id is not None:
                panel.erase_phantom_by_id(phantom_id)
        for batch in range(1, self.batches + 1):
            panel.erase_regions(REGION_PREFIX + str(batch))
        self._erase_links()
        self._erase_labels()
        self.sources, self.waiting = {}, set()
        self._fresh_counts()        # v3.15, L6
        self.head_id = self.foot_id = None
        self.asked = None
        self.rows, self.starts, self.batches = [], [], 0
        self.last_row = None
        self.notes = {}
        self.generation += 1

    def retire(self, destroy):
        """This list ends: its subscription let go and its drawing erased;
        with `destroy`, the panel too (M14: no empty switcher entry)."""
        self.retired = True
        clear(self.window, FIND_ALL, self.token)
        clear(self.window, NOT_IN_FRONT, self.token)    # review 9, F3
        viewer = self.viewer()
        if viewer is not None and self.sub is not None \
                and viewer.list_subscription(self.token) is self.sub:
            viewer.preview_clear(self.token)
        # Its subscriptions, in any Viewer or parked for an heir in another
        # window (review 3, 5); a newer list under the token keeps its own.
        V.list_release(self.token, None, sink=self)
        if _LISTS.get(self.window_id) is self:
            del _LISTS[self.window_id]
        if destroy:
            try:
                self.window.destroy_output_panel(NAME)
            except Exception:
                traceback.print_exc()
        else:
            try:
                self._reset()
            except Exception:
                traceback.print_exc()

    def keep_in_tab(self):
        """`keep in a tab` (Q6, 4.5.1): this list moves into a results tab
        beside its PDF -- its rows, the caret's row, its found links, its
        subscription -- and nothing is read again; the panel is destroyed
        (no empty switcher entry). A list whose rows no longer describe the
        PDF opens as a frozen tab, "the PDF changed"."""
        if self.retired:
            return
        view = self.pdf_view()
        if view is None or view.window() is None:
            self._line("PdfPane: the PDF of this list is not open",
                       press=True)
            return
        tab = _new_tab(view)
        kept = TabList.kept(self, tab)
        self.retired = True
        if _LISTS.get(self.window_id) is self:
            del _LISTS[self.window_id]
        try:
            self.window.destroy_output_panel(NAME)
        except Exception:
            traceback.print_exc()
        # "In the panel below" is false now: the tab's line instead (2.1,
        # finding 12).
        post(self.window, _listed_line(kept), FIND_ALL, kept.token)

    # -- links (8): text in the reserved run, underlined by a region

    def link_state(self, viewer):
        """None when a link column is drawn and may be looked up; else
        "no sidecar" (S1: no column, no note), "no tool" (the note), or
        "waiting" (reads closed: lookups wait)."""
        # The probe's cache only, never a probe: this runs on the UI thread
        # (v3.15, L8). With nothing cached, lookups go ahead, and the first
        # one's worker probes.
        if viewer is None or not viewer.has_sidecar():
            return "no sidecar"
        if viewer.tool_absent():
            return "no tool"
        if not viewer.reads_open:
            return "waiting"
        return None

    def _visible_views(self):
        """The views whose screen says which rows are on it."""
        return [self.panel]

    def _region_views(self):
        """The views that carry the list's regions: the panel's one."""
        return [self.panel]

    def visible_rows(self):
        """The rows on screen, in row order (8.2)."""
        rows = set()
        for view in self._visible_views():
            region = view.visible_region()
            first = view.rowcol(region.begin())[0] - self.FIRST_ROW_LINE
            last = view.rowcol(region.end())[0] - self.FIRST_ROW_LINE
            rows.update(range(max(0, first), min(len(self.rows), last + 1)))
        return sorted(rows)

    def _links_tick(self):
        """S2: rows on screen with no answer are queued, top first, one
        lookup at a time; a row scrolled away before its turn is dropped. A
        waiting row is its reserved spaces, in every state (8.2)."""
        if self.stale or self.inert or not self.rows:
            return
        viewer = self.viewer()
        why = self.link_state(viewer)
        if not self._may_look(why):
            return
        visible = self.visible_rows()
        on_screen = set(visible)
        for index in sorted(self.waiting - on_screen):
            if index != self.asked:
                self.waiting.discard(index)
        if self.sub is None \
                or viewer.list_subscription(self.token) is not self.sub:
            return                  # a carried list not adopted yet
        now = _clock()
        for index in visible:
            if self._wants(index, now):
                self.waiting.add(index)
        if self.asked is not None and self.asked_under != (viewer,
                                                           viewer.doc_gen):
            # The Viewer drops an answer read under another version (a
            # Reload of the same file moves doc_gen) or another Viewer (a
            # hand-over): the row is asked again, never waited on for good
            # (review 3, 1).
            self.asked = None
        if self.asked is not None or why == "waiting":
            # Reads closed: no lookup (the sidecar may be the next
            # build's); a waiting row stays spaces (C73).
            return
        for index in visible:
            if index in self.waiting and self._wants(index, now):
                self._ask(viewer, index)
                return

    # -- the bound on failed lookups (8.2, v3.14, v3.15)

    def _fresh_counts(self):
        """No failure counted, nothing paused."""
        self.pause = None           # (cause, reason): a cause of PAUSED
        self.pause_said = None      # its text, kept when it paused
        self.attempts = {}          # row -> its failed lookups
        self.failed_at = {}         # row -> when it last failed (_clock)
        self.fail_run = 0           # failures in a row, for the list
        self.fail_total = 0         # failures in all

    def _may_look(self, why):
        """May lookups go on now, given link_state's `why`? The tool absent
        pauses the list until the cache says otherwise (a changed
        synctex_path at the next tick, v3.15); failures and the sidecar
        gone pause it until Find All again."""
        if why == "no sidecar":
            return False
        if why == "no tool":
            self._pause_absent()
            return False
        if self.pause is not None and self.pause[0] in ("tool", "setting"):
            self.pause = None
            self._say()
            self._said()
        return self.pause is None

    def _wants(self, index, now):
        """Is row `index` to be looked up: never asked, or failed and
        within the bound -- fewer than ROW_ATTEMPTS failures, the last one
        RETRY_GAP_S ago or more. A found or `no source` row never again."""
        answer = self.sources.get(index)
        if answer is None:
            return True
        if answer[0] != "failed":
            return False
        return (self.attempts.get(index, 0) < ROW_ATTEMPTS
                and now - self.failed_at.get(index, now) >= RETRY_GAP_S)

    def _pause_for(self, cause, reason=None, said=None):
        """The list's lookups paused, its source-links line saying why, and
        one console line (v3.15). `said`: its text, when composed now (a
        set synctex_path's), else PAUSED's."""
        if self.pause == (cause, reason):
            return
        self.pause = (cause, reason)
        self.pause_said = said if said is not None else PAUSED[cause]
        print("PdfPane: Find All's source links paused -- %s"
              % self._pause_text())
        self._say()

    def _pdf(self):
        """The list's PDF -- its PDF view's key -- whose location's synctex
        its lookups run (the tool map: a SyncTeX's location is its PDF's),
        or None."""
        for window in sublime.windows():
            for view in window.views():
                if view.id() == self.pdf_view_id:
                    return view.settings().get("pdf_pane_path")
        return None

    def _pause_absent(self):
        """The probe found no synctex to run: paused on the set synctex_path
        that does not work, when there is one, else on "tool" -- the one
        place this choice is made (R3-7, F3)."""
        pdf = self._pdf()
        refusal = V.synctex_refusal(pdf)
        if refusal is None:
            return self._pause_for(
                "tool", said=PAUSED["tool"] % V.synctex_setting(pdf))
        self._pause_for("setting",
                        said=PAUSED["setting"] % R.tool_trouble([refusal]))

    def _pause_probe(self, reason):
        """The probe FAILED: on the set synctex_path when there is one
        (its short form, and the reason unless that already says it, C23),
        else on what failed -- WSL's own diagnostic keeps "probe", a native
        synctex that could not start or could not work "probe_broken"
        (xplat-fix part 2, L.5), anything else did not answer (R3-7)."""
        pdf = self._pdf()
        refusal = V.synctex_refusal(pdf)
        if refusal is not None:
            short = R.tool_trouble([refusal])
            if refusal[R.ENTRY_KIND] in ("unstartable", "broken"):
                said = PAUSED["setting"] % short + ", then Find All again"
            else:
                said = PAUSED["setting_probe"] % short
            return self._pause_for("setting_probe", reason, said)
        failure = V.synctex_failure(pdf)
        if R.reason_kind(failure) == "wsl_said":
            return self._pause_for(
                "probe", reason, PAUSED["probe"] % V.synctex_setting(pdf))
        if R.permanent_failure(failure):
            return self._pause_for(
                "probe_broken", reason, PAUSED["probe_broken"] % (
                    R.permanent_phrase(failure, "synctex"),
                    V.synctex_setting(pdf)))
        self._pause_for("probe_failed", reason)

    def _retry_all(self):
        """Find All again for the same list (v3.15, L4): every failed
        answer dropped (its `lookup failed` text stays until a new answer
        replaces it), the counts reset, the pause cleared -- the tool's is
        set again at the next tick if the cache still says absent -- and a
        tab's passes re-armed over the rows not answered."""
        failed = [i for i, a in self.sources.items() if a[0] == "failed"]
        for index in failed:
            del self.sources[index]
        paused = self.pause is not None
        self._fresh_counts()
        if paused or failed:
            self._say()
        return failed

    def _failed(self, index, answer):
        """A failed lookup of row `index`: kept as failed, counted, said on
        the console once per reason per list, and the list paused at the
        bound, or at once for the sidecar gone."""
        _kind, reason, detail, cause = (tuple(answer) + (None,) * 2)[:4]
        self.sources[index] = ("failed", reason)
        self.attempts[index] = self.attempts.get(index, 0) + 1
        self.failed_at[index] = _clock()
        self.fail_run += 1
        self.fail_total += 1
        if reason not in self.told:
            self.told.add(reason)
            print("PdfPane: SyncTeX lookup failed -- %s%s"
                  % (reason, " (%s)" % detail if detail else ""))
        if cause == "data":
            self._pause_for("data")
        elif cause == "probe":
            self._pause_probe(reason)
        elif self.fail_run >= FAIL_RUN or self.fail_total >= FAIL_CAP:
            self._pause_for("failures", reason)

    def _ask(self, viewer, index):
        self.asked = index
        self.asked_under = (viewer, viewer.doc_gen)
        row = self.rows[index]

        def done(answer, index=index, gen=self.generation):
            if self.retired or gen != self.generation:
                return
            # Only the row in flight answers: the Viewer drops an answer
            # under another doc_gen or Viewer (source_of_hit), so no late
            # one lands on a newer ask (C22: no test for it, review 4).
            self.asked = None
            self.waiting.discard(index)
            if answer[0] == "absent":
                # The worker's probe found no synctex: no answer, the row
                # stays blank, the list says why (v3.15).
                self._pause_absent()
                return
            if answer[0] == "failed":
                self._failed(index, answer)
            else:
                self.fail_run = 0
                self.sources[index] = answer
            if answer[0] == "source" and answer[4] \
                    and "stale" not in self.notes:
                self.notes["stale"] = _stale_note(answer)
                # The scope is the list's from its first link (C79): with
                # none drawn yet, a stale first answer dims them -- the
                # worker's verdict when the list opened (shown_stale) may
                # not be in yet, as at a rebuild's re-list.
                if not self.link_keys:
                    self.link_scope = LINK_DIM_SCOPE
                self._say()
            self._write_links([index])
            self._answered(index)

        why = viewer.source_of_hit(self.token, row, done)
        if why is not None:
            self.asked = None

    def _answered(self, index):
        """After an answer is written: a results tab keeps it and asks the
        next row (4.5.6). The panel asks at its tick."""

    def _column(self, index, view=None):
        """Where row `index`'s reserved run starts in `view` (the list's
        own by default), read from the row's text -- its label, frozen or
        not, padded to the list's width, then two spaces -- or None when
        the row has no room for one."""
        view = view or self.panel
        line = view.line(view.text_point(self.FIRST_ROW_LINE + index, 0))
        return self._run_in(line.a, view.substr(line))

    def _run_in(self, start, line):
        """Where the reserved run starts in a row's `line` of text, which
        starts at `start`, or None."""
        found = _LABEL_AT.match(line)
        if found is None:
            return None
        pad = max(0, self.width - len("p. %s:" % found.group(1)))
        at = found.end() + pad + 2
        return start + at if at + len(RESERVED) <= len(line) else None

    def _runs(self, indices):
        """{row: (where its run starts, the run's text now)} for `indices`.
        A few rows are read one by one; many -- a freeze, a restore -- from
        one read of the whole text, the offsets counted here, so a 10,000-row
        tab costs one call, not three a row (review 10, F1)."""
        view = self.panel
        out = {}
        if len(indices) <= _FEW_RUNS:
            for index in indices:
                at = self._column(index)
                if at is not None:
                    out[index] = (at, view.substr(
                        sublime.Region(at, at + len(RESERVED))))
            return out
        wanted = set(indices)
        text = view.substr(sublime.Region(0, view.size()))
        start = 0
        for number, line in enumerate(text.split("\n")):
            index = number - self.FIRST_ROW_LINE
            if index in wanted:
                at = self._run_in(start, line)
                if at is not None:
                    out[index] = (at, text[at:at + len(RESERVED)])
            start += len(line) + 1
        return out

    def _write_links(self, indices, marker=None):
        """Rows' link texts written into their reserved runs (8.2): each the
        same length as the run, so nothing after it moves -- a found link,
        cut in the middle to fit, or `no source`; with `marker`, that text
        in every run still blank (a freeze's `not looked up`). One
        TextCommand, inside the busy flag; the found links underlined."""
        if self.panel is None:
            return
        edits, regions = [], []
        for index, (at, here) in sorted(self._runs(indices).items()):
            if marker is not None:
                if here != RESERVED:
                    continue
                text, under = marker.ljust(LINK_WIDTH), 0
            else:
                answer = self.sources.get(index)
                if answer is None or here[LINK_WIDTH:] != "  ":
                    continue
                text, under = _link_text(answer)
            edits.append([at, at + LINK_WIDTH, text])
            if under:
                regions.append((index, sublime.Region(at, at + under)))
        if edits:
            self._write("", edits=edits)
        self._underline(regions)

    def _underline(self, regions):
        """(row, region) pairs underlined as links on every view of the list
        (8.2), in region keys of up to LINKS_PER_KEY links each: the last
        key is filled before a new one is made, so a tab whose every row is
        answered one at a time holds a few keys, not one per answer, and a
        clone, a close or a re-list's erase costs a call a key (review 10,
        F1). The hook finds a row's key in link_keys."""
        pending = list(regions)
        while pending:
            key = LINKS_PREFIX + str(self.link_batches)
            have = self.panel.get_regions(key) if self.link_batches else []
            room = LINKS_PER_KEY - len(have)
            if not self.link_batches or room <= 0:
                self.link_batches += 1
                key = LINKS_PREFIX + str(self.link_batches)
                have, room = [], LINKS_PER_KEY
            taken, pending = pending[:room], pending[room:]
            self._add_regions(key, have + [region for _i, region in taken],
                              self.link_scope, LINK_FLAGS)
            for index, _region in taken:
                self.link_keys[index] = key

    def _relink(self):
        """Every found link underlined again from the sources, its text
        already in the rows (a restore: regions do not survive a restart,
        RT2; a list kept in a tab); what was underlined before is erased
        first. The text is read once (F1)."""
        self._erase_links()
        if self.panel is None:
            return
        found = {index: answer for index, answer in self.sources.items()
                 if answer[0] == "source"}
        runs = self._runs(sorted(found))
        regions = []
        for index, (at, here) in sorted(runs.items()):
            text, under = _link_text(found[index])
            if here[:LINK_WIDTH] == text:
                regions.append((index, sublime.Region(at, at + under)))
        self._underline(regions)

    def _erase_links(self):
        """Every link region erased by key -- where the rows go (a reset: a
        re-list, a retired panel), a restore's leftovers -- and the hook
        knows none. A stale or inert panel keeps its links (S7)."""
        for view in self._region_views():
            _erase_numbered(view, LINKS_PREFIX)
        self.link_keys = {}
        self.link_batches = 0

    def _erase_labels(self):
        """Every page label's underline erased, one call a key, on every
        view of the list: where its rows go away (a reset, a re-list), and
        before they are drawn again from the text."""
        for view in self._region_views():
            if view is not None:
                _erase_numbered(view, LABEL_PREFIX)

    def _labels_from_text(self):
        """Every row's `p. N` underlined again from the text, read once
        (_ROW: a frozen label too), in keys of LABELS_PER_KEY rows, on
        every view: at a restore (a restart loses regions, RT2; a plugin
        reload leaves the older generation's) and after a freeze's ` (old)`,
        which goes in at each label's end -- whether Sublime stretches a
        region over text inserted there is unmeasured (RZ (2)), so the
        underline is put back on `p. N` alone."""
        tab = self.panel
        if tab is None:
            return
        self._erase_labels()
        text = tab.substr(sublime.Region(0, tab.size()))
        regions = [sublime.Region(found.start(), found.end())
                   for found in _ROW.finditer(text)]
        for number, at in enumerate(range(0, len(regions), LABELS_PER_KEY),
                                    1):
            self._add_regions(LABEL_PREFIX + str(number),
                              regions[at:at + LABELS_PER_KEY], LINK_SCOPE,
                              LINK_FLAGS)

    def link_index(self, view, point):
        """The row whose found link's region holds `point` in `view`, or
        None -- in every state of the list, a stale or inert one too (S7,
        his decision 2026-11-17)."""
        index = view.rowcol(point)[0] - self.FIRST_ROW_LINE
        key = self.link_keys.get(index)
        if key is None:
            return None
        if any(region.contains(point) for region in view.get_regions(key)):
            return index
        return None

    def open_source(self, index):
        """A double-click on a found link (8.2, v3.13): the .tex at its
        line, as inverse search opens it (`_inverse_done`), from the answer
        found -- never a new lookup -- in every reads state (C27, T18) and
        every state of the list: a stale or inert panel, a frozen tab (S7,
        his decision 2026-11-17)."""
        if self.retired:
            return
        answer = self.sources.get(index)
        if answer is None or answer[0] != "source":
            return
        path, line, column = answer[1:4]
        if not _isfile(path):
            # Moved, deleted, another machine: no empty buffer named like
            # the source (TAB-13b, T21).
            self._line("PdfPane: %s is no longer at %s"
                       % (listing._base(path), path), press=True)
            return
        window = self.window
        if window is None:
            return
        # The source takes the .tex's place beside the PDF (review F1).
        V.open_source(window, path, line, column,
                      self.identity.buffer if self.identity is not None
                      else None)

    def navigate(self, href):
        """A press on the header's `keep in a tab`."""
        if self.retired:
            return
        if href == "keep":
            self.keep_in_tab()

    # -- the tick

    def tick(self):
        """120 ms: a stale panel shown from the switcher is re-listed
        (C26, T8b); a viewport move no preview made is leaving (0.6 (b));
        the links of the rows on screen."""
        if self.retired or self.panel is None:
            return
        if not self.panel.is_valid():
            self.retire(destroy=False)
            return
        is_shown = shown(self.window)
        if self.stale and is_shown:
            self.relist()
            return
        if self.sub is None and not self.inert and not self.stale:
            self._adopt()
        self._front_seen()
        # A reads state that changed under a finished list says no new
        # status, so its header and foot follow it here (T18).
        self._reads_follow()
        self._tick_moved()
        if is_shown:
            self._links_tick()
        else:
            # Hidden or gone by any route -- Escape, the handoff's find
            # panel taking the slot: Find All's "in the panel below" goes,
            # if it is still the line standing (2.1, findings 12, 13), and
            # so does "not in front -- Enter brings it": no list takes
            # Enter now (review 9, F3).
            clear(self.window, FIND_ALL, self.token)
            clear(self.window, NOT_IN_FRONT, self.token)

    def _tick_moved(self):
        """0.6 (b): the previewed view's viewport moved by no preview --
        read as its place's reader_position(), the side preview_at was
        read on (C1)."""
        if self.anchor is not None and self.previewed:
            view = _view_by_id(self.preview_view_id) \
                if self.preview_view_id is not None else self.pdf_view()
            place = self.anchor["place"]
            if view is not None and self.preview_at is not None and max(
                    abs(a - b) for a, b in zip(place.reader_position(),
                                               self.preview_at)) > MOVED_PX:
                self.leaving()

    def _adopt(self):
        """A list a plugin reload carried, subscribed in its PDF's new
        Viewer once that has loaded (C34)."""
        carried = _CARRIED.get(self.window_id)
        viewer = self.viewer()
        if carried is None or viewer is None or not viewer.layout \
                or viewer.claim is None:
            return
        _CARRIED.pop(self.window_id, None)
        self.sub = viewer.list_adopt(self.token, self, carried)

    # -- a plugin reload (C34, L16)

    def carry(self):
        """This list as plain data, for the next generation."""
        sub = self.sub
        status = self.status
        return {
            "window": self.window_id, "view": self.pdf_view_id,
            "identity": _identity_out(self.identity),
            "n_pages": self.n_pages,
            "rows": [[row.page, row.ordinal, row.width_pt,
                      [list(rect) for rect in row.rects], row.text,
                      row.start, row.end] for row in self.rows],
            "starts": list(self.starts), "batches": self.batches,
            "sources": [[index] + list(answer)
                        for index, answer in sorted(self.sources.items())],
            "phantoms": [phantom_id for phantom_id in
                         (self.head_id, self.foot_id)
                         if phantom_id is not None],
            # Regions outlive a plugin reload in their view: the next
            # generation keeps their keys.
            "link_keys": [[index, key] for index, key
                          in sorted(self.link_keys.items())],
            "link_batches": self.link_batches,
            "link_scope": self.link_scope,
            "header": self.header,
            "frontier": sub.frontier if sub is not None else (
                status.frontier if status is not None else 0),
            "count": sub.count if sub is not None else len(self.rows),
            "pages": sub.pages if sub is not None else (
                status.pages if status is not None else 0),
            "final": sub.final if sub is not None else (
                status.state if status is not None and status.state in (
                    listing.DONE, listing.CAPPED) else None),
            "stopped": sub.stopped if sub is not None else None,
            "status": [status.state, status.header, status.line]
            if status is not None else None,
            "stale": self.stale, "inert": self.inert, "notes": self.notes,
            "reserved": self.reserved,
        }

    @classmethod
    def carried(cls, window, panel, data):
        """The List the generation before drew in `panel`, rebuilt: its
        rows and links kept, its phantoms erased by id and drawn again
        (their on_navigate is the old generation's, T11)."""
        self = cls.__new__(cls)
        cls._blank(self, window, data)
        self.panel = panel
        self._fill(data)
        return self

    def _fill(self, data):
        """A carried list's rows, links, notes and status, drawn again in
        its surface (`panel`) after the old generation's phantoms there
        are erased by id."""
        panel = self.panel
        for phantom_id in data["phantoms"]:
            panel.erase_phantom_by_id(phantom_id)
        self.rows = [listing.Row(page, ordinal, width_pt,
                                 tuple(tuple(r) for r in rects), text,
                                 start, end)
                     for page, ordinal, width_pt, rects, text, start, end
                     in data["rows"]]
        self.starts = list(data["starts"])
        self.batches = data["batches"]
        self.sources = {item[0]: tuple(item[1:]) for item in data["sources"]}
        self.header = data["header"]
        self.stale, self.inert = data["stale"], data["inert"]
        self.notes = dict(data["notes"])
        state = data["status"]
        if state is not None:
            stopped = data["final"] is None and state[0] in (
                listing.READING, listing.WAITING)
            line = state[2]
            if stopped:
                line = ('stopped at page %d: %s -- search "%s" and Find All '
                        'again to finish it'
                        % (data["frontier"] + 1, listing.RELOADED,
                           self.identity.query))
            self.status = listing.Status(
                listing.STOPPED if stopped else state[0],
                listing.STOPPED if stopped else state[1], line,
                not (self.stale or self.inert), data["frontier"],
                data["count"], data["pages"])
            if self.status.state not in listing.GONE:
                self.last_status = self.status
        self.drawn = True
        self.link_keys = {int(index): key
                          for index, key in data.get("link_keys") or ()}
        self.link_batches = data.get("link_batches") or 0
        self._say()

    def _blank(self, window, data):
        self.window = window
        self.window_id = window.id()
        self.token = "panel:%d" % self.window_id
        self.panel = None
        self.pdf_view_id = data["view"]
        # Creation (0.1): the slot from the carry, no Viewer until
        # list_adopt moves it there.
        self._set_identity(_identity_in(data["identity"]))
        self.n_pages = data["n_pages"]
        self.width = len("p. %d:" % max(1, self.n_pages))
        self.reserved = bool(data.get("reserved"))
        self.link_scope = data.get("link_scope") or LINK_SCOPE
        self.sub = None
        self.rows, self.starts, self.batches = [], [], 0
        self.status = None
        self.queued, self.drawn, self.retired, self.busy = [], False, False, \
            False
        self.anchor, self.previewed, self.preview_at = None, False, None
        self.preview_view_id = None
        self.last_row, self.armed = None, False
        self.stale = self.inert = False
        self.keep = None
        self.head_id = self.foot_id = None
        self.link_keys, self.link_batches = {}, 0
        self.sources, self.waiting = {}, set()
        self.asked = None
        self.asked_under = None
        self.notes = {}
        self.told = set()
        self._fresh_counts()
        self.claimed = None
        self.front_note = None
        self.header = ""
        self.generation = 0


# -- the results tab (4.5) ---------------------------------------------------

#: Only a results tab carries these (4.5.2): its Escape binding asks the
#: first; the other two keep its state (4.5.4) and every source found
#: (4.5.6), which Sublime's hot exit restores with the tab (RT2).
TAB_SETTING = V.RESULTS_TAB_SETTING     # one name with viewer.open_source
STATE_SETTING = "pdf_pane_matches_state"
SOURCES_SETTING = "pdf_pane_matches_sources"
#: The tab's own one-shot lines: the bar shows them while the tab has the
#: keyboard (RT6, T19).
TAB_STATUS = "pdfpane_matches"
#: The sources setting is written in batches this far apart, not per
#: answer (4.5.6), and at the freeze.
SOURCES_EVERY = 2.0
_clock = time.monotonic
#: A row label of a list not frozen yet, `p. 126` before its colon (C47).
_LABEL = re.compile(r"^p\. \d+(?=:)", re.M)
#: A row line, frozen or not.
_ROW = re.compile(r"^p\. \d+", re.M)

#: results tab buffer id -> TabList (C33): a tab's list is keyed by its
#: buffer, and its clones are the same list until the buffer's last view
#: closes (4.5.5). Frozen tabs stay here: their links still open.
_TABS = {}
#: What a plugin reload carried for a live tab, until its Viewer adopts it.
_CARRIED_TABS = {}

# Why a tab froze (4.5.4): stored at the freeze, never re-derived (TAB-4).
FROZE_CHANGED = "changed"
FROZE_CLOSED = "closed"
# Its Split View clone's load failed or found the file missing, its tab
# still open (E10K).
FROZE_UNOPENED = "unopened"
FROZE_MISSING = "missing"
FROZE_RESTART = "restart"
FROZE_REOPENED = "reopened"
FROZE_RELOADED = "reloaded"
FROZE_LOST = "lost"
#: R-REOPEN (the tool map): the PDF's tab was closed and opened again with
#: another tool; the file is the one the rows read.
FROZE_NEW_TOOL = "new tool"
#: The freezes with no Viewer of the PDF left: the rows kept, a follow
#: reopens it (its tab, where one is still open), as at its close.
_HELD_FREEZES = (FROZE_CLOSED, FROZE_UNOPENED, FROZE_MISSING,
                 FROZE_NEW_TOOL)
#: The tab's freeze for each cause listing.gone_status takes.
_FROZE_BY = {listing.CHANGED: FROZE_CHANGED, listing.CLOSED: FROZE_CLOSED,
             listing.UNOPENED: FROZE_UNOPENED,
             listing.MISSING: FROZE_MISSING,
             listing.REOPENED: FROZE_NEW_TOOL}


def _form():
    """`find_all_results`, read at each Find All (4.5.1): "panel" or "tab";
    anything else is the panel, with one console line (TAB-17)."""
    try:
        value = V.settings().get("find_all_results", "panel")
    except Exception:
        value = "panel"
    if value in ("panel", "tab"):
        return value
    print('PdfPane: find_all_results "%s" is not "panel" or "tab"; using '
          '"panel"' % (value,))
    return "panel"


#: (window id, group) -> the sheet id of the results tab PdfPane itself put
#: into that group's selection last (4.5.2, v3.12 findings 3, 4): the one
#: tab a new or reused results tab takes the place of. Module memory only:
#: a plugin reload or a restart loses it, and the next open just adds.
_PLACED = {}


def _new_tab(view):
    """A new results tab beside the PDF `view` in its group, as a selected
    pair (4.5.2, RT1 A8); beside a .tex | PDF pair it is the third pane
    (A10). No fallback: the plain open collapses his pair (A9). It takes
    the place of the results tab PdfPane put there last, if that is still
    selected (_place), and gets the keyboard."""
    window = view.window()
    # A PDF hidden behind his selection joins it first (084): the new tab
    # opens beside the focused sheet.
    V.focus_keeping_selection(window, view)
    group = window.get_view_index(view)[0]
    tab = window.new_file(sublime.ADD_TO_SELECTION)
    _place(window, group, tab, view.buffer_id(), new=True)
    return tab


def _sheet_ids(sheets):
    return [sheet.id() for sheet in sheets]


def _holds_pdf(sheets, buffer):
    """Does a group's selection hold a view of the PDF `buffer`? An image
    or HTML sheet has no view (UI 17)."""
    for sheet in sheets:
        view = sheet.view()
        if view is not None and view.buffer_id() == buffer:
            return True
    return False


def _place(window, group, tab, buffer, new=False):
    """`tab`, a results tab in `group` of `window`, selected and given the
    keyboard (4.5.2, v3.12): where that group's selection holds a view of
    the PDF `buffer`, the tab recorded for the group leaves the selection
    if it is still in it, and `tab` joins it -- everything else selected
    stays, results tabs he selected himself too. V.select_in_group gives
    select_sheets every group's current selection with only this group's
    changed, so it holds whether it sets one group or the whole window
    (finding 16). In a group
    without the PDF it is an ordinary focus_view (finding 15); a reused tab
    already selected only gets the keyboard, the record left alone (review
    9, F2, F6). Then
    focus_view on the tab -- where the keyboard lands after select_sheets
    varies (rig) -- and the record is the tab."""
    sheet = tab.sheet()
    if sheet is None or group < 0:
        window.focus_view(tab)
        return
    mine = list(window.selected_sheets_in_group(group))
    if not new and sheet.id() in _sheet_ids(mine):
        # A reused tab already selected needs no placing: it takes the
        # keyboard and nothing else changes, the record included -- PdfPane
        # did not put it there, so the record stays on the tab it did put
        # there (review 9, F2, F6). A new tab is selected already by
        # new_file(ADD_TO_SELECTION), and takes the record's place.
        window.focus_view(tab)
        return
    if _holds_pdf(mine, buffer):
        recorded = _PLACED.get((window.id(), group))
        wanted = [other for other in mine
                  if other.id() != recorded or other.id() == sheet.id()]
        if sheet.id() not in _sheet_ids(wanted):
            wanted.append(sheet)
        if _sheet_ids(wanted) != _sheet_ids(mine):
            V.select_in_group(window, group, wanted)
    window.focus_view(tab)
    _PLACED[(window.id(), group)] = sheet.id()


def _open_tab(window, view, viewer):
    """Find All in the tab form (4.5.2): the same list in a tab of any
    window, not frozen, is shown -- reading nothing when finished, and
    continued from its frontier when stopped; else a new tab beside the
    PDF. Returns the line Find says, "" when a tab is shown."""
    session = viewer.search
    if session is not None:
        for held in list(_TABS.values()):
            if held.frozen is None and not held.retired \
                    and held.same(viewer, session.query, session.flags):
                return _shown(window, held, held.again(view, viewer))
    refused = viewer.list_refusal()
    if refused is not None:
        return refused
    tab = _new_tab(view)
    lst = TabList(window, view, viewer, tab)
    sub, line = viewer.list_open(lst.token, lst)
    if sub is None:                     # list_refusal said yes: never
        lst.retired = True
        try:
            tab.close()
        except Exception:
            traceback.print_exc()
        return line
    lst.sub = sub
    _TABS[lst.tab_buffer] = lst
    lst.draw()
    lst.show()
    return _shown(window, lst)


def _projection(identity):
    """The identity's savable projection, the tab's mirror (0.1, ID-5):
    path, claim, built, query, flags; the numbers as digit strings, since
    st_mtime_ns and a build's ns exceed 2**53 (savenet.identity_text)."""
    claim = identity.claim
    return {"path": identity.path,
            "claim": [str(int(n)) for n in claim] if claim is not None
            else None,
            "built": str(int(identity.built)) if identity.built is not None
            else None,
            "query": identity.query,
            "flags": [bool(flag) for flag in identity.flags]
            if identity.flags is not None else None}


def _plain_of_mirror(mirror, buffer):
    """A mirror read back as _identity_out's plain data, for a restore
    (0.1's restore mover): no Viewer, `buffer` the restored view's."""
    claim = mirror.get("claim")
    built = mirror.get("built")
    flags = mirror["flags"]
    if not isinstance(mirror["query"], str) or len(flags) != 3:
        raise ValueError("not a list's identity")
    return {"buffer": buffer, "path": mirror.get("path") or "",
            "claim": [int(n) for n in claim] if claim else None,
            "built": int(built) if built is not None else None,
            "query": mirror["query"], "flags": [bool(f) for f in flags]}


def _sources_in(entries):
    """pdf_pane_matches_sources read back: row -> answer. Each entry names
    its kind (v3.15, L14): [row, "source", path, line, col], [row, "none",
    why] or [row, "failed", why]; an entry of the earlier shape ([row,
    path, line, col] or [row, None, why]) is read as it was written."""
    out = {}
    for entry in entries or ():
        try:
            kind = entry[1]
            if kind in ("none", "failed"):
                out[int(entry[0])] = (kind, str(entry[2]))
            elif kind == "source":
                out[int(entry[0])] = ("source", str(entry[2]), int(entry[3]),
                                      int(entry[4]), False)
            elif kind is None:
                out[int(entry[0])] = ("none", str(entry[2]))
            else:
                out[int(entry[0])] = ("source", str(entry[1]), int(entry[2]),
                                      int(entry[3]), False)
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _froze_words(frozen):
    """(what the rows are, what came before a row not looked up, the way
    on) for a freeze's stored cause (4.5.4)."""
    cause = frozen.get("cause")
    name = frozen.get("name") or "the PDF"
    if cause == FROZE_CHANGED:
        return ("as read before the PDF changed", "the PDF changed",
                "Find All lists the current version")
    if cause == FROZE_CLOSED:
        return ("as read before %s was closed" % name, "%s was closed" % name,
                "open it and Find All again")
    if cause == FROZE_UNOPENED:
        return ("as read before %s could not be opened" % name,
                "%s could not be opened" % name,
                "its tab says why; once it opens, Find All again")
    if cause == FROZE_MISSING:
        return ("as read before %s went missing" % name,
                "%s went missing" % name,
                "once it is back, Reload its tab and Find All again")
    if cause == FROZE_NEW_TOOL:
        return ("as read before %s was reopened with another tool" % name,
                "%s was reopened with another tool" % name,
                "Find All again to list it")
    if cause == FROZE_RESTART:
        return ("as read before Sublime was closed", "Sublime was closed",
                "Find All lists it again")
    if cause == FROZE_RELOADED:
        return ("as read before PdfPane was reloaded", "PdfPane was reloaded",
                "Find All lists it again")
    return ("this tab was reopened without its list", "this tab was reopened",
            "Find All lists it again")


def _facts_text(facts):
    """The last state's facts, kept by a freeze (TAB-3): `listed pages
    1–339 of 1,321, unfinished, 2,880 matches`, with the cap and the
    unreadable note as they were."""
    n_pages = facts.get("n_pages") or 0
    frontier = facts.get("frontier") or 0
    count = facts.get("count") or 0
    if frontier > 0:
        listed = "listed pages 1–%s of %s" % ("{:,}".format(frontier),
                                               "{:,}".format(n_pages))
    else:
        listed = "no page of %s listed" % "{:,}".format(n_pages)
    state = facts.get("state")
    matches = listing._count(count, "match", "matches")
    if state == listing.DONE:
        end = "finished"
        matches += " on " + listing._count(facts.get("pages") or 0, "page",
                                           "pages")
    elif state == listing.CAPPED:
        end = "stopped at the limit of %s" % "{:,}".format(listing.CAP)
    else:
        end = "unfinished"
    return "%s, %s, %s%s" % (listed, end, matches, facts.get("unreadable", ""))


class TabList(List):
    """A results tab's list (4.5): one per Find All, opened beside its PDF,
    keyed by the tab's buffer (C33). The rows, preview, follow and links
    are List's; what differs is here:

      * its surface is every view of the tab's buffer: writes go through
        one (`panel`, the primary), each outline batch goes to all, and a
        bare Split View clone is dressed at its first activation or
        on_clone (RT4);
      * in sight is a selected sheet of any view of the PDF's buffer, whose
        Viewer is looked up by buffer (4.5.3); its one-shot lines are the
        tab's own status (RT6);
      * Escape puts back while an anchor is held and never closes it;
      * it FREEZES when its PDF changed or closed (his answer, 4.5.4): ` (old)`
        on every label, its found links still live, the build they come
        from first in its header and foot (C73);
      * its identity's projection is mirrored in `pdf_pane_matches_state`
        on every view, written before the slot (I9, I10), with the last
        state's facts beside it; every row's source is looked up in the
        background and kept in `pdf_pane_matches_sources` (4.5.6);
      * hot exit, a project switch and a plugin reload find it again
        (C48)."""

    state = None                # pdf_pane_matches_state, as last written
    frozen = None               # {"cause", "name", "when"} once frozen
    closed = False              # its buffer's last view closed (C46)
    # A closed-frozen tab's reopen (4.5.4, v3.16 A; v3.18) is List's open
    # (pending, opens, pressed_from; _open .. _landed).
    # The route a restore came by ("restart", "reloaded", "reopened"):
    # the one that lost a closed-frozen tab's rows (v3.17, F4).
    lost_by = None

    def __init__(self, window, view, viewer, tab):
        List.__init__(self, window, view, viewer)
        self._tab_init(tab)

    def _tab_init(self, tab):
        self.panel = tab
        self.tab_buffer = tab.buffer_id()
        self.token = "tab:%d" % self.tab_buffer
        self.window_id = None
        if self.state is None:
            self.state = {}
        self.caret_view_id = None
        self.tab_line = None        # the not-in-sight or frozen line
        self.column = False         # a link column was ever drawn
        self.dirty_since = None     # sources answered, not yet written
        self.scan = 0               # the first row maybe not looked up
        self.n_rows = 0             # rows a frozen tab shows

    @property
    def window(self):
        view = self.panel
        window = view.window() if view is not None else None
        return window if window is not None else self._window

    @window.setter
    def window(self, value):
        self._window = value

    def views(self):
        """Every open view of the tab's buffer, the primary first."""
        primary = self.panel
        if primary is None:
            return []
        try:
            found = list(primary.buffer().views())
        except Exception:
            found = []
        if not any(view.id() == primary.id() for view in found):
            found.insert(0, primary)
        return [view for view in found if view.id() not in V.CLOSED]

    # -- identity: the mirror (I9, I10)

    def _mirror(self, value):
        """The projection on every view of the buffer, before the slot."""
        self._store(dict(self.state or {}, identity=_projection(value)))
        self._mirrored = value

    def _set_identity(self, value):
        """Creation writes the mirror too (I9); a move has written it."""
        if value is not getattr(self, "_mirrored", None):
            self._mirror(value)
        listing.Holder._set_identity(self, value)

    def move_identity(self, **changes):
        List.move_identity(self, **changes)
        if "path" in changes and not self.retired:
            self._rename()

    def _store(self, state):
        for view in self.views():
            view.settings().set(STATE_SETTING, state)
        self.state = state

    def _said(self):
        """The state setting at every state edge (TAB-3), and whether a
        link column applies (a sidecar and the tool): a freeze at the PDF's
        close, its Viewer gone, still marks the rows never looked up."""
        viewer = self.viewer()
        if self.reserved or (viewer is not None and self.link_state(viewer)
                             in (None, "waiting")):
            self.column = True
        if self.frozen is None:
            self._store(dict(self.state or {}, facts=self._facts(),
                             notes=dict(self.notes), column=self.column,
                             link_scope=self.link_scope))

    def _facts(self):
        # The last state's facts (TAB-3): a gone status (CHANGED, CLOSED)
        # says only that the rows are old, never how far they went -- a
        # panel made inert and then kept says what it had read (review 8).
        status = self.status
        if status is not None and status.state in listing.GONE:
            status = self.last_status
        sub = self.sub
        if status is not None:
            frontier, count, pages = status.frontier, status.count, \
                status.pages
        elif sub is not None:
            frontier, count, pages = sub.frontier, sub.count, sub.pages
        else:
            frontier, count, pages = 0, len(self.rows), 0
        viewer = self.viewer()
        unreadable = ""
        if viewer is not None:
            try:
                unreadable = listing.unreadable_note(
                    page for page in viewer._list_facts().unreadable
                    if page < frontier)
            except Exception:
                traceback.print_exc()
        return {"state": status.state if status is not None
                else listing.READING, "frontier": frontier, "count": count,
                "pages": pages, "n_pages": self.n_pages,
                "unreadable": unreadable}

    # -- the surface

    def _tab_name(self):
        ident = self.identity
        name = 'Find All "%s" — %s' % (_one_line(ident.query or ""),
                                       os.path.basename(ident.path or ""))
        return name + " (old)" if self.frozen is not None else name

    def _rename(self):
        name = self._tab_name()
        for view in self.views():
            # A results tab names no file (K-CAP); a saved one is let go.
            V.caption_if_nameless(view, name)

    def _dress(self, view):
        """A view of the tab's buffer as a results tab: its settings (a
        Split View clone has none of them, RT4), read-only."""
        settings = view.settings()
        for key, value in (("gutter", False), ("line_numbers", False),
                           ("word_wrap", False), (SETTING, True),
                           (TAB_SETTING, True)):
            settings.set(key, value)
        if self.state:
            settings.set(STATE_SETTING, self.state)
        settings.set(SOURCES_SETTING, self._sources_out())
        view.set_read_only(True)

    def _prepare(self):
        tab = self.panel
        for view in self.views():
            self._dress(view)
        try:
            tab.set_scratch(True)       # closing it asks nothing (RT2)
        except Exception:
            traceback.print_exc()
        self._rename()
        _assign_syntax(tab)

    def show(self):
        """The tab selected and focused, in whatever window it is now, by
        _place's rule (4.5.2, P12): a reused tab that is not selected
        takes the recorded tab's place beside the PDF; never focus_view
        alone there, which collapses the selection (UI-F)."""
        tab = self.panel
        window = tab.window() if tab is not None else None
        if window is not None:
            _place(window, window.get_view_index(tab)[0], tab,
                   self.buffer_id)

    def _region_views(self):
        """Every view of the buffer (4.5.5: a clone has no regions of its
        own, RT4)."""
        return self.views()

    def _visible_views(self):
        return self.views() or [self.panel]

    def _caret_view(self):
        if self.caret_view_id is not None:
            view = next((view for view in self.views()
                         if view.id() == self.caret_view_id), None)
            if view is not None:
                return view
        return self.panel

    def adopt_view(self, view):
        """A view of the buffer that is no results tab yet -- a Split View
        clone, at the first of its on_activated and on_clone (RT4): the
        settings, every outline batch and link underline so far and the
        one-shot line."""
        if view.settings().get(TAB_SETTING) or self.retired:
            return
        self._dress(view)
        primary = self.panel
        if primary is not None and primary.id() != view.id():
            for batch in range(1, self.batches + 1):
                key = REGION_PREFIX + str(batch)
                view.add_regions(key, primary.get_regions(key), REGION_SCOPE,
                                 "", sublime.DRAW_NO_FILL)
            # The page labels' underline, every key of it (U7): by batch
            # while live, by LABELS_PER_KEY once drawn from the text.
            batch = 1
            while True:
                key = LABEL_PREFIX + str(batch)
                labels = primary.get_regions(key)
                if not labels:
                    break
                view.add_regions(key, labels, LINK_SCOPE, "", LINK_FLAGS)
                batch += 1
            for key in sorted(set(self.link_keys.values())):
                view.add_regions(key, primary.get_regions(key),
                                 self.link_scope, "", LINK_FLAGS)
        if self.tab_line is not None:
            view.set_status(TAB_STATUS, self.tab_line)

    def _tab_status(self, text):
        """The tab's own one-shot line on every view of it (T19), or None
        to take it down."""
        self.tab_line = text
        for view in self.views():
            if text is None:
                view.erase_status(TAB_STATUS)
            else:
                view.set_status(TAB_STATUS, text)

    def _line(self, text, press=False):
        self._tab_status(text)

    # -- in sight, preview, follow, Escape (4.5.3)

    def _sight_windows(self):
        """A results tab follows into a clone in any window (RT1 C1, C2)."""
        return sublime.windows()


    def _not_in_sight(self):
        self._tab_status("PdfPane: the PDF is not in sight -- Enter goes "
                         "there; put this tab beside it to preview")

    def _sight_ok(self):
        if self.tab_line is not None:
            self._tab_status(None)

    def selection_moved(self, view=None):
        # A write's own selection event (RT3) comes on every view of the
        # buffer: it must not make another view the caret's (review 8).
        if self.frozen is not None or self.busy or self.retired:
            return
        if view is not None:
            self.caret_view_id = view.id()
        List.selection_moved(self, view)

    def _usable(self):
        if self.frozen is not None:
            return "PdfPane: this list is frozen -- %s" % _froze_words(
                self.frozen)[2]
        return List._usable(self)

    def follow(self, view=None):
        """Enter or a double-click in `view`: its own caret's row, in
        whichever view of the tab it was pressed (review 8). In a tab
        frozen because its PDF was closed, holding its rows, the PDF is
        reopened at the row's match (4.5.4, v3.16 A); any other frozen tab
        says why its rows do nothing."""
        if self.frozen is not None:
            if self.reopens():
                self._reopen(view)
            else:
                self._line(self._frozen_refusal())
            return
        if view is not None:
            self.caret_view_id = view.id()
        List.follow(self)

    # -- following a closed PDF's frozen row (4.5.4, v3.16 A; v3.17; v3.18)

    def reopens(self):
        """Does following a row reopen the PDF: frozen because its PDF was
        closed (or its clone could not open it: _HELD_FREEZES), the row
        data still held -- such a freeze in this session and plugin
        generation (C87)."""
        return self.frozen is not None and not self.retired \
            and self.frozen.get("cause") in _HELD_FREEZES and bool(self.rows)

    def _frozen_refusal(self):
        """A frozen tab's line at Enter: a closed-frozen tab whose rows a
        restart, a plugin reload or a project switch lost names that route
        (v3.17, F4; v3.18: every plugin reload; the review of a57ac5c: the
        project switch); every other one says its cause's way on."""
        frozen = self.frozen
        lost = {"restart": "across the restart",
                "reloaded": "across the plugin reload",
                "reopened": "when this tab was reopened"}.get(self.lost_by)
        if frozen.get("cause") in _HELD_FREEZES and lost is not None:
            return ("PdfPane: this list is frozen -- %s, and its matches "
                    "were not kept %s -- open the PDF and Find All again"
                    % (_froze_words(frozen)[1], lost))
        return self._usable()

    def _reopen(self, view):
        """A follow pressed in `view` (the tab or a clone of it, whose own
        caret says the row, review 8): the PDF reopened in the pressing
        view's window (F16) through pdfpane.open_at, the one route into a
        tab (F10), joining that group's selection (R5) -- only while the
        PDF shows, or the file is, the version the list read (C88); else
        the true line (Z15). Its landing is owed to `pending`, latest
        wins (C89, R3)."""
        if view is not None:
            self.caret_view_id = view.id()
        index = self.row_at_caret()
        if index is None:
            return
        row = self.rows[index]
        self.pressed_from = view.id() if view is not None else (
            self.panel.id() if self.panel is not None else None)
        open_at = getattr(getattr(_package, "pdfpane", None), "open_at",
                          None)
        if open_at is None:
            # A staged or stopped generation (R15): nothing posted, nothing
            # owed.
            self.pending = None
            return
        window = view.window() if view is not None else None
        window = window or self.window
        if window is None:
            return
        path = self.identity.path
        name = os.path.basename(path)
        found = V.find_view(window, path)
        if found is None:
            self._open_if_read(open_at, window, path, row)
            return
        viewer = V.viewer_of(found)
        if V.sleeping(viewer):
            # W5 (#6, AS-3): its tab asleep, the open route (W3) -- woken,
            # loaded, landed on the row -- never "not ready yet".
            self._open_if_read(open_at, window, path, row)
            return
        if viewer is not None and viewer.layout \
                and viewer.claim is not None:
            if listing.rows_valid(self.identity, viewer.claim):
                self._open(open_at, window, path, row)
                return
            # The open tab shows another version: one stat tells whether a
            # reload would help (R1, C100).
            disk = V.file_state(path)
            if listing.rows_valid(self.identity, disk):
                self._refuse(window, "PdfPane: the open %s is not the version "
                             "this list read -- reload it, or Find All "
                             "again" % name)
            elif disk is None:
                self._refuse(window, "PdfPane: %s is no longer at %s"
                             % (name, path))
            else:
                self._refuse(window, "PdfPane: %s changed since this list "
                             "read it -- Find All again" % name)
            return
        if found.get_status("pdfpane_err"):
            # Locked, or kept with its error (R6, C102): focused, a locked
            # one asks, and its own line says why. No landing waits.
            self.pending = None
            open_at(window, path)
            return
        if self.pending is not None:
            # This list's own open still loading (R3, C101): the later row
            # is the one it lands on.
            self.pending = (self.pending[0], row, window)
            self._opening(window, name, row)
            return
        # Still loading, and no open of this list's (he opened it, or
        # another list did): said, nothing owed (C94).
        self._refuse(window, "PdfPane: %s is not ready yet" % name)

    def deactivated(self):
        """The tab's deactivation: leaving (0.6 (a)), and its one-shot
        line goes (TAB-10)."""
        self.leaving()
        if self.tab_line is not None:
            self._tab_status(None)

    def holds_anchor(self):
        """Escape's context: a live tab's list holds an anchor."""
        return self.frozen is None and self.anchor is not None

    def put_back(self):
        """Escape in the tab (4.5.3, C29): with an anchor held, the PDF put
        back where it was before the list moved it, in the same Viewer and
        version only; the tab and the keyboard stay. False without one."""
        anchor, self.anchor = self.anchor, None
        previewed, self.previewed = self.previewed, False
        if anchor is None:
            return False
        viewer = self.viewer()
        if previewed and viewer is not None and anchor["viewer"] is viewer \
                and anchor["doc_gen"] == viewer.doc_gen:
            anchor["place"].put_back(anchor["position"])
            viewer.preview_put_back(self.token, anchor["session"],
                                    anchor["cursor"])
        return True

    def keep_in_tab(self):
        """A tab is kept already."""

    def list_rows(self, rows):
        if self.frozen is None:
            List.list_rows(self, rows)

    def list_status(self, status):
        if self.frozen is None:
            List.list_status(self, status)

    def _header_links(self):
        return ""

    # -- the status

    def _head_text(self):
        if self.frozen is None:
            return List._head_text(self)
        return "— " + self._frozen_line(head=True)

    def _foot_text(self):
        if self.frozen is None:
            return List._foot_text(self)
        return self._frozen_line()

    def _frozen_line(self, head=False):
        """`source links: from the build of 14 Nov 14:02 -- frozen: as read
        before the PDF changed (14 Nov 14:32) -- listed pages 1–339 of
        1,321, unfinished, 2,880 matches -- Find All lists the current
        version` (4.5.4); the header without the way on."""
        frozen = self.frozen
        if frozen.get("cause") == FROZE_LOST:
            line = "frozen: this list's state could not be kept"
            return line if head else line + " -- Find All lists it again"
        phrase, _before, how = _froze_words(frozen)
        when = frozen.get("when")
        # Two times, named apart (v3.12, finding 7): the build the links
        # come from first, so a narrow tab shows it (finding 17); the
        # freeze's own after its cause (none after a restart).
        line = self._links_first() + "frozen: " + phrase
        if when:
            line += " (%s)" % _when(int(when))
        facts = (self.state or {}).get("facts")
        if facts:
            line += " -- " + _facts_text(facts)
        line += self._notes_text()
        return line if head else line + " -- " + how

    # -- links

    def _has_links(self):
        """A link column was drawn (a frozen tab's Viewer may be gone), or
        a link was found."""
        return self.column or List._has_links(self)

    def _links_later(self):
        """A frozen tab looks up nothing more, whatever the PDF does."""
        return "" if self.frozen is not None else List._links_later(self)

    def _dated(self):
        """A frozen tab says its links' build always (4.5.4, C30)."""
        return self.frozen is not None or List._dated(self)

    def _links_tick(self):
        """4.5.6: every row looked up, one at a time, rows on screen first
        -- while the list reads too, as in the panel -- then the rest in row
        order, in the background: those only while the text worker has
        nothing to do. None outside `claimed`."""
        if self.frozen is not None or not self.rows:
            return
        viewer = self.viewer()
        why = self.link_state(viewer)
        if not self._may_look(why):
            return
        self.column = True
        visible = self.visible_rows()
        on_screen = set(visible)
        for index in sorted(self.waiting - on_screen):
            if index != self.asked:
                self.waiting.discard(index)
        now = _clock()
        for index in visible:
            if self._wants(index, now):
                self.waiting.add(index)
        self._lookup_next(viewer, why, visible)

    def _lookup_next(self, viewer, why, visible):
        if self.sub is None or viewer is None \
                or viewer.list_subscription(self.token) is not self.sub:
            return
        if self.asked is not None and self.asked_under != (viewer,
                                                           viewer.doc_gen):
            self.asked = None
        if self.asked is not None or why == "waiting" \
                or self.pause is not None:
            return
        if any(other is not self and other.asked is not None
               for other in list(_TABS.values())):
            return                  # one synctex at a time
        # Rows on screen as the panel looks them up, while reading too (the
        # coordinator's call, review 8: else "…" stands for the whole read);
        # only the rows off screen wait for an idle text worker (4.5.6).
        now = _clock()
        index = next((i for i in visible if self._wants(i, now)), None)
        if index is None:
            if not viewer.text_idle():
                return              # below everything else (4.5.6)
            while self.scan < len(self.rows) and self.scan in self.sources:
                self.scan += 1
            if self.scan < len(self.rows):
                index = self.scan
            else:
                index = self._retry_next(now)
            if index is None:
                return
        self._ask(viewer, index)

    def _retry_next(self, now):
        """The tab's retry pass, after the background pass (v3.14): the
        lowest failed row within the bound that is due now; None when none
        is (a row whose gap is not over waits for a later tick, so every
        failed row gets its second attempt -- review 11, F4)."""
        failed = sorted(i for i, a in self.sources.items()
                        if a[0] == "failed")
        due = [i for i in failed if self._wants(i, now)]
        return due[0] if due else None

    def _retry_all(self):
        """List's reset, and the tab's background pass rewound to the lowest
        failed row dropped, so the rows off screen are asked again too
        (review 11, F1: else Find All again retried only the rows on
        screen)."""
        failed = List._retry_all(self)
        if failed:
            self.scan = min(self.scan, min(failed))
        return failed

    def _answered(self, index):
        if self.dirty_since is None:
            self.dirty_since = _clock()
        if self.frozen is None and not self.retired \
                and self.pause is None:
            viewer = self.viewer()
            why = self.link_state(viewer)
            if why in (None, "waiting"):
                self._lookup_next(viewer, why, self.visible_rows())

    def _sources_out(self):
        out = []
        for index, answer in sorted(self.sources.items()):
            if answer[0] == "source":
                out.append([index, "source", answer[1], answer[2],
                            answer[3]])
            else:
                # "none" or "failed", with the kind (v3.15, L14).
                out.append([index, answer[0], answer[1]])
        return out

    def _flush_sources(self):
        """Every answer into pdf_pane_matches_sources, absolute paths as
        found (TAB-13: no base to be relative to), on every view."""
        out = self._sources_out()
        for view in self.views():
            view.settings().set(SOURCES_SETTING, out)
        self.dirty_since = None

    def _mark_unlooked(self):
        """A freeze's link column (TAB-7): `not looked up` written into the
        run of every row never looked up, in one TextCommand (RT9: 10,000
        such writes in 0.14-0.26 s); a found link's text stays as it is."""
        if self.column:
            self._write_links([index for index in range(self.n_rows)
                               if index not in self.sources],
                              marker=NOT_LOOKED_UP)

    # -- the tick

    def tick(self):
        if self.retired or self.panel is None:
            return
        if self.frozen is not None:
            return
        if self.sub is None:
            self._adopt()
        self._reads_follow()
        self._tick_moved()
        self._links_tick()
        if self.dirty_since is not None \
                and _clock() - self.dirty_since >= SOURCES_EVERY:
            self._flush_sources()

    def _adopt(self):
        carried = _CARRIED_TABS.get(self.tab_buffer)
        viewer = self.viewer()
        if carried is None or viewer is None or not viewer.layout \
                or viewer.claim is None:
            return
        _CARRIED_TABS.pop(self.tab_buffer, None)
        self.sub = viewer.list_adopt(self.token, self, carried)

    # -- freezing (4.5.4)

    def _gone(self, cause):
        self.freeze(_FROZE_BY[cause])

    def freeze(self, cause, dated=True):
        """The rows no longer describe an open PDF: one rewrite (C47) --
        ` (old)` after every label, last row first, inside the busy flag,
        the undo stack cleared -- the name `… (old)`, the header and status
        with the cause, its time and the last state's facts after the
        links' build (C73), every found link live, rows never looked up
        marked, the row data dropped -- kept at a CLOSED freeze (or another
        of _HELD_FREEZES), whose rows reopen the PDF (4.5.4, v3.16 A; Z6).
        `dated`: the freeze's own date and time, unknown for a restart."""
        if self.frozen is not None or self.retired:
            return
        _CARRIED_TABS.pop(self.tab_buffer, None)
        viewer = self.viewer()
        if viewer is not None:
            viewer.preview_clear(self.token)
            if self.link_state(viewer) in (None, "waiting"):
                self.column = True
        if self.reserved:
            self.column = True
        V.list_release(self.token, None, sink=self)
        self.sub = None
        self.anchor, self.previewed = None, False
        self.asked = None
        # A frozen tab looks nothing up again: no pause part, whose retry
        # tail would be false here; its rows' `lookup failed` stands (L5).
        self.pause = None
        self.n_rows = len(self.rows) or self._row_lines()
        self.frozen = {
            "cause": cause,
            "name": os.path.basename(self.identity.path or "")
            if self.identity is not None else "",
            "when": str(time.time_ns()) if dated else None}
        self._relabel()
        # The labels stay underlined, put back on `p. N` (his decision).
        self._labels_from_text()
        if cause not in _HELD_FREEZES:
            self.rows = []
        self.starts = []
        self.waiting = set()
        self.generation += 1
        self._rename()
        if self.tab_line is not None:
            self._tab_status(None)
        if self.drawn:
            self._mark_unlooked()
        self._store(dict(self.state or {}, frozen=self.frozen))
        self._flush_sources()
        self._say()

    def _row_lines(self):
        tab = self.panel
        text = tab.substr(sublime.Region(0, tab.size()))
        return len(_ROW.findall(text))

    def _relabel(self):
        """` (old)` inserted before every label's colon in one TextCommand
        (RT9: outlines, links and the caret move with the text). A label
        already frozen matches no more, so it is never `(old) (old)`."""
        tab = self.panel
        text = tab.substr(sublime.Region(0, tab.size()))
        points = [match.end() for match in _LABEL.finditer(text)]
        if points:
            self._write(" (old)", points=points)

    # -- the end of a tab's list

    def retire(self, destroy=False):
        self._end()

    def _end(self):
        """The list lets go: unsubscribed wherever it is, no more writes
        (its closed flag, C46, not is_valid()); a reopen's landing owed is
        dropped (Z8), and a closed-frozen tab's band in the PDF it reopened
        goes, that Viewer found by path (F18)."""
        self.retired = True
        self.pending = None
        clear(self.window, FIND_ALL, self.token)
        viewer = self.viewer()
        if viewer is not None and self.sub is not None \
                and viewer.list_subscription(self.token) is self.sub:
            viewer.preview_clear(self.token)
        if self.frozen is not None \
                and self.frozen.get("cause") in _HELD_FREEZES \
                and self.identity is not None and self.identity.path:
            try:
                found = V.find_view(None, self.identity.path)
                landed = V.viewer_of(found) if found is not None else None
                if landed is not None:
                    landed.preview_clear(self.token)
            except Exception:
                traceback.print_exc()
        V.list_release(self.token, None, sink=self)
        self.sub = None
        if _TABS.get(self.tab_buffer) is self:
            del _TABS[self.tab_buffer]
        _CARRIED_TABS.pop(self.tab_buffer, None)

    def view_closed(self, view_id):
        """View `view_id` of the tab closed (view_gone): at the buffer's
        last one the list ends (4.5.5, T16); otherwise writes go through
        another. The rest by the windows, not through the closed view's
        buffer: after Close Selected Tabs the closed primary can be invalid
        already (closesel rig: from 11 ms), and through it the old route
        never reached a clone (rig2 S3)."""
        rest = _open_views(self.tab_buffer, view_id, sublime.windows())
        if not rest:
            self.closed = True
            self._end()
            return
        if self.panel is not None and self.panel.id() == view_id:
            self.panel = rest[0]

    def saved(self):
        """Saved (on_post_save): the tab is his file now (TAB-17, C39). The
        list lets go, PdfPane's settings, outlines, links and lines go, and
        the text stays as saved."""
        views = self.views()
        tab = self.panel
        self._end()
        for view in views:
            settings = view.settings()
            for key in (SETTING, TAB_SETTING, STATE_SETTING,
                        SOURCES_SETTING):
                settings.erase(key)
            for batch in range(1, self.batches + 1):
                view.erase_regions(REGION_PREFIX + str(batch))
            _erase_numbered(view, LINKS_PREFIX)
            # An ordinary file now: nothing in it is a link (U10).
            _erase_numbered(view, LABEL_PREFIX)
            view.erase_status(TAB_STATUS)
            view.set_read_only(False)
        if tab is not None:
            for key in (HEAD_KEY, FOOT_KEY):
                try:
                    tab.erase_phantoms(key)
                except Exception:
                    traceback.print_exc()

    # -- made from what is there: keep in a tab, a reload, a restore

    @classmethod
    def kept(cls, lst, tab):
        """The panel's list `lst` moved into the results tab `tab` (Q6,
        4.5.1, T17): its rows, text, outlines, caret and found links, its
        subscription under the tab's token, nothing read again; its
        identity mirrored at once (ID-4) and every found link written."""
        self = cls.__new__(cls)
        for key, value in lst.__dict__.items():
            if key != "identity":
                self.__dict__[key] = value
        self._window = lst.window
        self.rows, self.starts = list(lst.rows), list(lst.starts)
        self.sources, self.notes = dict(lst.sources), dict(lst.notes)
        self.attempts, self.failed_at = dict(lst.attempts), dict(lst.failed_at)
        self.told = set(lst.told)
        self.link_keys, self.link_batches = {}, 0
        self.waiting, self.queued = set(), []
        self.head_id = self.foot_id = None
        self.busy = self.armed = False
        self.asked = self.asked_under = None
        self.retired = False
        stale = lst.stale or lst.inert
        self.stale = self.inert = False
        self.state = {}
        self._tab_init(tab)
        self._set_identity(lst.identity)
        panel = lst.panel
        text = panel.substr(sublime.Region(0, panel.size()))
        selection = panel.sel()
        caret = selection[-1].b if len(selection) else len(lst.header) + 1
        self._prepare()
        self._write(text, clear=True)
        for batch in range(1, self.batches + 1):
            key = REGION_PREFIX + str(batch)
            self._add_regions(key, panel.get_regions(key))
            # The page labels' underline with them (v3.17, F12; U9).
            key = LABEL_PREFIX + str(batch)
            labels = panel.get_regions(key)
            if labels:
                self._add_regions(key, labels, LINK_SCOPE, LINK_FLAGS)
        self._caret(caret)
        self.drawn = True
        viewer = lst.viewer()
        moved = viewer is not None and lst.sub is not None \
            and viewer.list_move(lst.token, self.token, self)
        if not moved:
            self.sub = None
        if lst.window_id in _CARRIED:
            _CARRIED_TABS[self.tab_buffer] = _CARRIED.pop(lst.window_id)
        self.column = bool(self.sources) or lst.reserved \
            or lst.link_state(viewer) in (None, "waiting")
        _TABS[self.tab_buffer] = self
        self._relink()              # its found links, underlined in the tab
        self._say()
        self._said()
        self._flush_sources()
        if stale:
            self.freeze(FROZE_CHANGED)
        return self

    @classmethod
    def carried_tab(cls, view, data):
        """A live tab the generation before drew, rebuilt in `view` (T11):
        rows, links and status kept, its old phantoms erased by id and
        drawn again, a list that was reading stopped with how to finish it;
        adopted by its PDF's Viewer at the next tick."""
        self = cls.__new__(cls)
        cls._blank(self, view.window() or sublime.active_window(), data)
        self._tab_init(view)
        self._fill(data)
        self.column = bool(data.get("column")) or bool(self.sources)
        self._mirror(self.identity)
        self._said()
        _TABS[self.tab_buffer] = self
        _CARRIED_TABS[self.tab_buffer] = data
        return self

    @classmethod
    def restored(cls, view, route):
        """A results tab with no List (4.5.4, C48): Sublime's hot exit at a
        restart (`route` "restart", at plugin_loaded), a reload that brought
        no list for it ("reloaded", plugin_loaded too), a project switch
        (on_load) or anything else ("reopened"). Its phantoms are gone (RT2) or dead (a
        reload), so ours are erased by key and drawn from the settings. A
        tab frozen before keeps its labels and header; any other is frozen
        now, with its route's cause. Settings that cannot be read give the
        "could not be kept" header and no links."""
        self = cls.__new__(cls)
        settings = view.settings()
        state = settings.get(STATE_SETTING)
        try:
            plain = _plain_of_mirror(state["identity"], view.buffer_id())
            facts = state.get("facts") or {}
            usable = isinstance(facts, dict)
        except Exception:
            plain, facts, usable = None, {}, False
        if not usable:
            plain = {"buffer": view.buffer_id(), "path": "", "claim": None,
                     "built": None, "query": "", "flags": [False] * 3}
        data = {"view": None, "identity": plain,
                "n_pages": facts.get("n_pages") or 1}
        cls._blank(self, view.window() or sublime.active_window(), data)
        self.state = dict(state) if usable else {}
        self._tab_init(view)
        # Its rows are not here: a closed-frozen tab's follow names the
        # route that lost them (v3.17, F4). Its labels are underlined again
        # from the text, as its links are from the sources (U8).
        self.lost_by = route
        try:
            self._labels_from_text()
        except Exception:
            traceback.print_exc()
        for key in (HEAD_KEY, FOOT_KEY):
            try:
                view.erase_phantoms(key)
            except Exception:
                traceback.print_exc()
        self.header = view.substr(view.line(0))
        self.drawn = True
        _TABS[self.tab_buffer] = self
        if not usable:
            self.frozen = {"cause": FROZE_LOST}
            self._say()
            return self
        self.notes = dict(state.get("notes") or {})
        self.column = bool(state.get("column"))
        self.link_scope = state.get("link_scope") or LINK_SCOPE
        self.sources = _sources_in(settings.get(SOURCES_SETTING))
        # The links' text came back with the tab; their underlines did not
        # (RT2), so they are drawn again from the sources (P16).
        self._relink()
        frozen = state.get("frozen")
        if isinstance(frozen, dict):
            self.frozen = dict(frozen)
            self.n_rows = self._row_lines()
            self._say()
        else:
            self.freeze({"restart": FROZE_RESTART,
                         "reloaded": FROZE_RELOADED}.get(route,
                                                         FROZE_REOPENED),
                        dated=route != "restart")
        return self

    def carry(self):
        data = List.carry(self)
        data["tab"] = self.tab_buffer
        data["column"] = self.column
        return data


def _identity_out(identity):
    """A list's identity as plain data, for a plugin reload (C34): what
    stays true across it -- buffer, path, claim, build, query, flags. The
    Viewer, its doc_gen and the session's search_gen mean nothing in the
    next generation (0.1)."""
    claim = identity.claim
    return {"buffer": identity.buffer, "path": identity.path,
            "claim": list(claim) if claim is not None else None,
            "built": identity.built, "query": identity.query,
            "flags": list(identity.flags)}


def _identity_in(data):
    """_identity_out's value read back: an identity with no Viewer."""
    claim = data["claim"]
    return listing.Identity(
        data["buffer"], data["path"], tuple(claim) if claim else None,
        data["built"], None, None, None, data["query"],
        pdftext.Flags(*data["flags"]))


def _clear(panel):
    """A panel a list was drawn in before, by this generation or one whose
    List is gone: its text, every outline key and every phantom of ours
    (L30: a create_output_panel would collapse them to 0, R2)."""
    for key in (HEAD_KEY, FOOT_KEY):
        try:
            panel.erase_phantoms(key)
        except Exception:
            pass
    _erase_numbered(panel, REGION_PREFIX)
    _erase_numbered(panel, LINKS_PREFIX)
    _erase_numbered(panel, LABEL_PREFIX)


# -- the tick ----------------------------------------------------------------

def listing_now():
    """Is any panel list open, or a results tab not frozen? Asked by the
    Viewers' poll, on the async thread, before it hands `tick` to the UI
    thread."""
    return bool(_LISTS) or any(tab.frozen is None
                               for tab in list(_TABS.values()))


def tick():
    """Every list's tick, on the UI thread, at the Viewers' own poll (every
    `poll_ms`, 120 by default): the links, the stale panel shown, the
    viewport moved (List.tick)."""
    for lst in list(_LISTS.values()) + list(_TABS.values()):
        try:
            lst.tick()
        except Exception:
            traceback.print_exc()


# -- what pdfpane.py's listener and commands call ------------------------------

def selection_modified(view):
    lst = list_of(view)
    if lst is not None:
        lst.selection_moved(view)


def activated(view):
    """A view activated: a list whose PDF is in sight now drops its
    not-in-front note (review 4, N1)."""
    for lst in list(_LISTS.values()):
        try:
            if not lst.retired and lst.panel is not None:
                lst._front_seen()
        except Exception:
            traceback.print_exc()


def deactivated(view):
    lst = list_of(view)
    if lst is not None:
        lst.deactivated()


def follow(view):
    lst = list_of(view)
    if lst is not None:
        if isinstance(lst, TabList):
            lst.follow(view)
        else:
            lst.follow()


def link_at(view, event):
    """The row of the found link a double-click's second press lands on in
    `view` -- its event point (window_to_text) inside the link's underline
    region -- or None: no event, no list, no link there (8.2, v3.13; rig
    Q-LC). A stale or inert list's links are links too (S7)."""
    lst = list_of(view)
    if lst is None or not isinstance(event, dict):
        return None
    try:
        point = view.window_to_text((event["x"], event["y"]))
    except Exception:
        return None
    return lst.link_index(view, point)


def open_link(view, index):
    """The source of row `index`'s found link, opened (8.2)."""
    lst = list_of(view)
    if lst is not None:
        lst.open_source(index)


def follows(view, event=None):
    """Does a double-click in `view` follow its row (4.3)? In a list, but
    not in a frozen tab, where it is Sublime's word selection (T24) --
    except a tab frozen because its PDF was closed that still holds its
    rows, whose follow reopens the PDF (4.5.4, v3.16 A), and a press on an
    underlined page label in any frozen tab, which says the line Enter
    says (his rule, 2026-11-16: "a link is a link, whether it works or
    not"; review 2, W7). `event` is the press's (window_to_text)."""
    lst = list_of(view)
    if lst is None:
        return False
    if getattr(lst, "frozen", None) is None or lst.reopens():
        return True
    return _on_label(view, event)


def _on_label(view, event):
    """Is the press `event` in `view` on a page label's underline?"""
    if not isinstance(event, dict):
        return False
    try:
        point = view.window_to_text((event["x"], event["y"]))
    except Exception:
        return False
    batch = 1
    while True:
        regions = view.get_regions(LABEL_PREFIX + str(batch))
        if not regions:
            return False
        if any(region.contains(point) for region in regions):
            return True
        batch += 1


def frozen_saved(path, before, after):
    """The ninth identity mover's list side (0.1; v3.17 F9; v3.18 R7, R8):
    our own text-free save claimed `path` (the path after the save) anew,
    from the claim `before` to `after`. Every closed-frozen tab holding its
    rows whose path names that PDF and whose claim is `before` moves to
    `after` (move_identity: its mirror, then the slot) -- the same text, so
    its rows still reopen it; its build's time stays. Each list in its own
    try: a raise leaves that one at its old claim, one console line
    (C103)."""
    if before is None or after is None:
        return
    for tab in list(_TABS.values()):
        try:
            if not tab.reopens() or tab.identity.claim != before \
                    or V.savenet.names_the_pdf(tab.identity.path,
                                               path) == "not":
                continue
            tab.move_identity(claim=after)
        except Exception as e:
            print("PdfPane: a frozen Find All list of %s kept the version "
                  "before the save (%s)" % (os.path.basename(path), e))


def anchored(view):
    """`pdfpane_matches_anchor`: is `view` a results tab whose list holds
    an anchor, so Escape puts back (4.5.3)?"""
    lst = list_of(view)
    return isinstance(lst, TabList) and lst.holds_anchor()


def put_back(view):
    """Escape in a results tab with an anchor held (4.5.3, C29)."""
    lst = list_of(view)
    return isinstance(lst, TabList) and lst.put_back()


def view_seen(view):
    """A view activated, or cloned (on_activated comes first, RT4): a view
    of a results tab's buffer that is no results tab yet is dressed (a
    Split View clone); a results tab with no List is restored -- frozen,
    "reopened without its list" (C48: the project switch activates the
    tab before its on_load)."""
    if view is None:
        return
    try:
        tab = _TABS.get(view.buffer_id())
        if tab is not None:
            tab.adopt_view(view)
        elif view.settings().get(TAB_SETTING):
            TabList.restored(view, "reopened")
    except Exception:
        traceback.print_exc()


def loaded(view):
    """on_load: the project switch's route back for a results tab, a new
    view with its settings (RT2)."""
    view_seen(view)


def saved(view):
    """on_post_save: a results tab saved is his file now (C39, T23)."""
    try:
        tab = _TABS.get(view.buffer_id()) if view is not None else None
        if tab is not None:
            tab.saved()
    except Exception:
        traceback.print_exc()


def escape(view):
    lst = list_of(view)
    if lst is not None:
        lst.escape()
        return True
    return False


def handoff(view, command, args=None, window_command=False):
    """A find key pressed in the panel (4.3, L28, C20): the keyboard goes
    to the list's PDF view -- brought forward when it is not in sight --
    and one tick later that key's own PdfPane command runs there, as it
    does in the tab. The move is leaving (0.6 (a)): a preview goes on
    Back first."""
    lst = list_of(view)
    if lst is None:
        return
    target = lst.pdf_view()
    if target is None or V.viewer_of(target) is None:
        sublime.status_message("PdfPane: the PDF of this list is not open")
        return
    lst.leaving()
    window = target.window() or lst.window
    V.focus_keeping_selection(window, target)   # beside his selection (084)

    def run():
        if window_command:
            window.run_command(command, args or {})
        else:
            target.run_command(command, args or {})
    sublime.set_timeout(run, 0)


def _open_views(buffer_id, closed_id, windows):
    """The open views of buffer `buffer_id` in `windows`, view `closed_id`
    left out: listed in a window -- a view Close Selected Tabs closed is in
    none at its post-command (closesel rig, 4215 + 4213) -- and none a
    window close has closed already (V.CLOSED: those stay listed until the
    act ends)."""
    return [view for window in windows for view in window.views()
            if view.id() != closed_id and view.id() not in V.CLOSED
            and view.buffer_id() == buffer_id]


def panel_lists(window, buffer_id):
    """The Find All panel list `window` shows of the PDF buffer
    `buffer_id`, as a list of none or one: the tool map's R-REOPEN names it
    before a reopen, which closes it with the PDF's last view in that
    window (view_gone; V7, declared X-REOPEN-PANEL)."""
    lst = _LISTS.get(window.id()) if window is not None else None
    if lst is None or lst.retired or lst.identity is None \
            or lst.identity.buffer != buffer_id:
        return []
    return [lst]


def view_closed(view):
    """A view closed (on_close): view_gone."""
    view_gone(view.id(), view.buffer_id())


def view_gone(view_id, buffer_id):
    """View `view_id` of buffer `buffer_id` closed -- at its on_close, or
    at the post-command of Close Selected Tabs, which fires no on_close and
    by then may have left the view invalid (closesel rig): by ids, the
    other views by their windows. A results tab's: its list ends at its
    buffer's last view (T16). A PDF view: a list asked from it moves to
    another view of its buffer -- in the same window for the panel, which
    is destroyed once the window shows none (L14, C2); in any window for a
    tab, whose freeze, if none is left, has come at on_pre_close (T9) --
    or, for a list parked for an heir that got no Viewer, at this on_close
    just before, V.lists_parked_last_close (E10)."""
    tab = _TABS.get(buffer_id)
    if tab is not None:
        tab.view_closed(view_id)
    for tab in list(_TABS.values()):
        if tab.pdf_view_id != view_id or tab.frozen is not None:
            continue
        others = _open_views(tab.buffer_id, view_id, sublime.windows())
        if others:
            tab.pdf_view_id = others[0].id()
        elif tab.sub is None:
            # Its PDF's last view, and no Viewer had adopted the list yet
            # (a reload's carry before its tick): none will tell it the PDF
            # closed, so it is frozen here (review 8).
            tab.freeze(FROZE_CLOSED)
    for lst in list(_LISTS.values()):
        if lst.pdf_view_id != view_id:
            continue
        others = _open_views(lst.buffer_id, view_id, [lst.window])
        if others:
            lst.pdf_view_id = others[0].id()
        else:
            lst.retire(destroy=True)


def window_closed(window):
    """A window closing: its list lets go of its Viewer."""
    lst = _LISTS.get(window.id())
    if lst is not None:
        lst.retire(destroy=False)


def carry_out():
    """Every panel list, as plain data (C34), by window, and every live
    results tab's under "tabs", by its buffer (T11): the next generation
    draws them again in the same panels and tabs. A frozen tab needs no
    carry: its settings hold all it shows."""
    out = {}
    for window_id, lst in _LISTS.items():
        if lst.panel is None or lst.retired:
            continue
        try:
            out[str(window_id)] = lst.carry()
        except Exception as e:
            print("PdfPane: the reload could not carry the Find All list "
                  "(%s)" % e)
    tabs = {}
    for buffer, tab in _TABS.items():
        if tab.retired or tab.frozen is not None or tab.panel is None:
            continue
        try:
            tabs[str(buffer)] = tab.carry()
        except Exception as e:
            print("PdfPane: the reload could not carry a Find All tab (%s)"
                  % e)
    out["tabs"] = tabs
    return out


def carry_in(carry):
    """At plugin_loaded: each window's list rebuilt in its panel; a panel
    of ours with no carried list is destroyed, so the switcher keeps no
    empty entry (L16)."""
    _CARRIED.clear()
    _CARRIED_TABS.clear()
    _tabs_in(carry)
    carry = carry or {}
    for window in sublime.windows():
        try:
            panel = window.find_output_panel(NAME)
        except Exception:
            panel = None
        data = carry.get(str(window.id()))
        if panel is None:
            continue
        if data is None:
            try:
                window.destroy_output_panel(NAME)
            except Exception:
                traceback.print_exc()
            continue
        try:
            lst = List.carried(window, panel, data)
        except Exception:
            traceback.print_exc()
            window.destroy_output_panel(NAME)
            continue
        _LISTS[window.id()] = lst
        if not (lst.stale or lst.inert):
            _CARRIED[window.id()] = data


def _tabs_in(carry):
    """At plugin_loaded, every results tab (C48): a live tab the reload
    carried is rebuilt; any other is restored from its settings -- at a
    restart, the plugin host's first start, as "before Sublime was closed";
    at a reload that brought no list for it (its hand-over dropped as
    another version's, the carry or this tab's raising) as "before PdfPane
    was reloaded" (review 8). Sublime has put every restored tab in
    window.views() already, and sends a restart no on_load (RT2)."""
    tabs = (carry or {}).get("tabs") or {}
    route = "reloaded" if V.started_before() else "restart"
    for window in sublime.windows():
        for view in window.views():
            try:
                if view.buffer_id() in _TABS \
                        or not view.settings().get(TAB_SETTING):
                    continue
                data = tabs.get(str(view.buffer_id()))
                if data is not None:
                    TabList.carried_tab(view, data)
                else:
                    TabList.restored(view, route)
            except Exception:
                traceback.print_exc()


def shutdown():
    """The generation stops: no List acts any more (matches carries them
    first, carry_out)."""
    for lst in list(_LISTS.values()) + list(_TABS.values()):
        lst.retired = True
    _LISTS.clear()
    _TABS.clear()

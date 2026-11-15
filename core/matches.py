"""Find All's list of every match, in the bottom panel.

The design is `find-all/design.md` v3.5: the panel 4.1-4.4, writing 0.5,
leaving 0.6, the status 0.3, identity 0.1, a new version of the PDF (his
Q2, section 5), rows 7, links 8. This is build step 3, the panel form only;
the results tab (4.5) is step 3b, and the panel's `keep in a tab` header
link belongs to it (`_header_links` is where it goes).

What reads and what the rows are is the Viewer's (core/viewer.py, its list
driver) and core/listing.py's; this module draws them and answers the
reader. One `List` per window: it is the Viewer's sink (list_rows,
list_status) under its token, the panel's window.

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
    (0.3), said by listing.status at every edge of reading.
  * **Links** are looked up for the rows on screen, one at a time, at the
    Viewers' own poll (8.2, `tick`): no timer of this module's (his rule).

UI thread only.

One thing here rests on a fact nobody measured: Row.start and Row.end are
Python code-point offsets, and the outline's region adds them to the
point the row was written at. If Sublime counted a character outside the
BMP (U+1D400's math letters) as two, an outline on a row holding one
before the match would sit one character late per such letter. The rig
has not been asked (docs/VERIFY.md's Find All boxes).
"""

import html
import os
import time
import traceback

from . import host as sublime
from . import listing
from . import pdftext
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
#: The gap before a link, on a wrapper outside the <a> (C24, R5).
LINK_GAP_PX = 24
#: Phantom colours are var(--...) only, so a scheme switch redraws them in
#: the new scheme's colours (S10, C44).
DIM = "color(var(--foreground) alpha(0.5))"
SOFT = "color(var(--foreground) alpha(0.7))"
#: How far the PDF's viewport may sit from where a preview put it before
#: that is his own scroll (0.6 (b)): a pixel or two of the editor's own
#: rounding is not a move.
MOVED_PX = 2.0
#: One region key per appended batch (M10); their scope, the closest one to
#: the page's own yellow match band (M9, C18).
REGION_PREFIX = "pdfpane_m_"
REGION_SCOPE = "region.yellowish"
HEAD_KEY, FOOT_KEY, LINK_KEY = "pdfpane_mh", "pdfpane_mf", "pdfpane_ml"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
           "Oct", "Nov", "Dec")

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
    """The List whose panel `view` is, or None."""
    if view is None or not view.settings().get(PANEL_SETTING):
        return None
    for lst in _LISTS.values():
        if lst.panel is not None and lst.panel.id() == view.id():
            return lst
    return None


def shown(window):
    """Is the window's list panel the panel shown? `pdfpane_matches_shown`,
    the context Escape in the PDF tab asks (U13, L27)."""
    try:
        return window is not None and window.active_panel() == PANEL
    except Exception:
        return False


def _syntax():
    try:
        found = sublime.find_resources(SYNTAX)
    except Exception:
        found = None
    if not found:
        return None
    ours = "/%s/" % __name__.split(".")[0]
    return next((path for path in found if ours in path), found[0])


def _in_sight(view):
    """Is `view` a selected sheet of its group (C28, C45): what a preview
    may scroll. Side-by-side tabs and Split View are selected sheets."""
    window = view.window() if view is not None else None
    if window is None:
        return False
    try:
        group, _index = window.get_view_index(view)
        sheet = view.sheet()
        if group < 0 or sheet is None:
            return False
        return any(other.id() == sheet.id()
                   for other in window.selected_sheets_in_group(group))
    except Exception:
        traceback.print_exc()
        return False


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
    """A query as the header's one line: a newline in a regex shown as
    \\n, or the header takes two lines and every row sits one line below
    where the caret's row is read (review 3, 6)."""
    return text.replace("\r", "\\r").replace("\n", "\\n")


def _escape(text):
    return html.escape(text, quote=True)


# -- opening ---------------------------------------------------------------

def open(window, view, viewer):
    """Find All: list the live search of `viewer` in `window`'s panel,
    asked from `view` (the PDF tab or a clone of it). Returns the line Find
    says, "" when the list is shown. The caller has already checked that
    the live search is the find field's (U14).

    The same list again (0.1) is shown and focused and reads nothing more
    when it is finished; one stopped for a reason that is not final goes on
    from its frontier, its rows kept (L18, 4.5.2). Anything else replaces
    the window's list (0.4)."""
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
            return ""
        if held.same(viewer, session.query, session.flags):
            return held.again(view, viewer)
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
    return ""


class List(listing.Holder):
    """One window's panel list: the Viewer's sink, the panel's text, its
    phantoms and outlines, the reader's anchor. Its identity is the one
    slot `identity` (0.1): made by the Viewer's list_open (a new list, a
    re-list) or by `carried`, moved only by `move_identity`, and read by
    everything here, its subscription included."""

    FIRST_ROW_LINE = 2          # the header, a blank line, then the rows

    def __init__(self, window, view, viewer):
        self.window = window
        self.window_id = window.id()
        self.token = "panel:%d" % self.window_id
        self.panel = None
        self.pdf_view_id = view.id()
        self.n_pages = viewer.n_pages()
        self.width = len("p. %d:" % max(1, self.n_pages))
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
        self.last_row = None
        self.armed = False
        # Q2: rows of a version no longer on screen.
        self.stale = False          # hidden at the change: re-listed on show
        self.inert = False          # no session to re-list with
        self.keep = None            # (page, ordinal) the caret goes back to
        # Links (8).
        self.head_id = None
        self.foot_id = None
        self.links = {}             # row index -> phantom id
        self.sources = {}           # row index -> ("source", ...)/("none", why)
        self.waiting = set()        # rows showing the dim "..."
        self.asked = None           # the row in flight
        self.asked_under = None     # (Viewer, doc_gen) it was asked under
        self.notes = {}             # header notes: "tool", "stale"
        self.claimed = None         # the reads state the labels were drawn in
        self.front_note = None      # the not-in-front line, on the foot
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
            _one_line(ident.query), os.path.basename(ident.path),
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
        new session of the same query becomes live on it."""
        self.pdf_view_id = view.id()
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
        """(view, viewer, place) to preview and follow in, or Nones."""
        view = self.pdf_view()
        viewer = V.viewer_of(view) if view is not None else None
        if viewer is None or not viewer.layout:
            return view, None, None
        return view, viewer, viewer.place(view)

    # -- the panel

    def find_panel(self):
        panel = self.window.find_output_panel(NAME)
        if panel is None:
            panel = self.window.create_output_panel(NAME)
        return panel

    def draw(self):
        """The panel cleared of whatever list was there (L30) and this one's
        header written; what arrived before it, flushed."""
        panel = self.find_panel()
        self.panel = panel
        settings = panel.settings()
        for key, value in (("gutter", False), ("line_numbers", False),
                           ("word_wrap", False), ("scroll_past_end", False),
                           ("draw_white_space", "none"),
                           (SETTING, True), (PANEL_SETTING, True)):
            settings.set(key, value)
        syntax = _syntax()
        if syntax is not None:
            try:
                panel.assign_syntax(syntax)
            except Exception:
                traceback.print_exc()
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

    def show(self):
        """Shown, and the keyboard in it (R1: show_panel does not focus)."""
        panel = self.panel or self.find_panel()
        self.panel = panel
        self.window.run_command("show_panel", {"panel": PANEL})
        self.window.focus_view(panel)
        if self.stale:
            self.relist()

    def _write(self, text, clear=False, span=None):
        """One write (0.5): read-only around it, the undo stack cleared,
        and inside the busy flag, which the write's own selection event
        meets (RT3)."""
        panel = self.panel
        self.busy = True
        try:
            panel.set_read_only(False)
            args = {"text": text, "clear": clear}
            if span is not None:
                args["span"] = list(span)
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
        lines = []
        for row in rows:
            label = ("p. %d:" % (row.page + 1)).ljust(self.width) + "  "
            line = label + row.text + "\n"
            self.starts.append(at)
            regions.append(sublime.Region(at + len(label) + row.start,
                                          at + len(label) + row.end))
            lines.append(line)
            at += len(line)
        self.rows.extend(rows)
        self._write("".join(lines))
        self.batches += 1
        panel.add_regions(REGION_PREFIX + str(self.batches), regions,
                          REGION_SCOPE, "", sublime.DRAW_NO_FILL)
        self._foot()
        if self.keep is not None:
            self._restore_caret()

    def list_status(self, status):
        if self.retired:
            return
        if not self.drawn:
            self.queued.append(("status", status))
            return
        if sublime.retired:
            return                  # the generation stops; matches carries
        if status.state == listing.CHANGED:
            self.sub = None
            self.status = status
            self._changed()
            return
        if status.state == listing.CLOSED:
            self.sub = None
            self.retire(destroy=True)
            return
        self.status = status
        self._labels_follow()
        self._say()

    # -- the status phantoms (0.3)

    def _head_text(self):
        status = self.status
        if self.inert:
            state = "the PDF changed"
        elif self.stale:
            state = "the PDF changed -- listed again when shown"
        elif status is None:
            state = listing.READING
        else:
            state = status.header
        notes = "".join(self.notes[key] for key in ("tool", "stale")
                        if key in self.notes)
        return "— %s%s%s" % (state, notes, self._header_links())

    def _header_links(self):
        """Where the panel's `keep in a tab` link goes (Q6, step 3b)."""
        return ""

    def _foot_text(self):
        if self.inert:
            return ('the PDF changed -- these rows are the version read '
                    'before; search "%s" and Find All again to list the '
                    'current one' % self.identity.query)
        if self.stale:
            return ("the PDF changed -- these rows are the version read "
                    "before; they are listed again when this panel is shown")
        if self.status is None:
            return listing.READING
        return self.status.line

    def _say(self):
        panel = self.panel
        if panel is None:
            return
        if self.head_id is not None:
            panel.erase_phantom_by_id(self.head_id)
        self.head_id = panel.add_phantom(
            HEAD_KEY, sublime.Region(len(self.header)),
            '<body id="pdfpane-matches-head"><span style="color: %s">'
            '&nbsp;&nbsp;%s</span></body>' % (SOFT,
                                               _escape(self._head_text())),
            sublime.LAYOUT_INLINE)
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
        """The not-in-front line on the status phantom too (section 1):
        the status bar shows the PDF tab's key only while that tab is the
        window's active view, and a tab covering it is not (review 3, 3).
        None takes it down."""
        if note != self.front_note:
            self.front_note = note
            self._foot()

    def _line(self, text):
        """A one-shot line on the PDF tab's own find key, which the status
        bar shows while the list has the keyboard (C25, L29); nothing is set
        on the panel view (R3: never shown)."""
        viewer = self.viewer()
        if viewer is not None:
            viewer.set_find_status(text)
        else:
            sublime.status_message(text)

    # -- the caret: preview (4.3, 4.4)

    def row_at_caret(self):
        """The row of sel()[-1].b, or None on the header and the blank
        line (M14: several carets, the last one's)."""
        selection = self.panel.sel()
        if not len(selection):
            return None
        line = self.panel.rowcol(selection[-1].b)[0]
        index = line - self.FIRST_ROW_LINE
        return index if 0 <= index < len(self.rows) else None

    def selection_moved(self):
        """on_selection_modified: a preview once a tick, of the row the
        caret is on now, when that row changed. Events inside the list's
        own writes are not his (busy)."""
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

    def preview(self, index):
        why = self._usable()
        if why is not None:
            self._line(why)
            return
        view, viewer, place = self.live_viewer()
        if place is None:
            return
        if not _in_sight(view):
            # A view not in sight is never scrolled (C28): L13.
            line = ("PdfPane: %s is not in front -- Enter brings it"
                    % os.path.basename(self.identity.path))
            self._line(line)
            self._front(line[len("PdfPane: "):])
            return
        self._front(None)
        if self.anchor is None or self.anchor["viewer"] is not viewer \
                or self.anchor["place"] is not place \
                or self.anchor["doc_gen"] != viewer.doc_gen:
            self._take_anchor(viewer, place)
        viewer.preview_hit(place, self.token, self.rows[index])
        self.previewed = True
        self.preview_at = view.viewport_position()

    def follow(self):
        """Enter, keypad Enter, a double-click (4.4): Back returns to the
        anchor, the PDF gets the keyboard on the match."""
        index = self.row_at_caret()
        if index is None:
            return
        why = self._usable()
        if why is not None:
            self._line(why)
            return
        view, viewer, place = self.live_viewer()
        if place is None:
            return
        if not _in_sight(view):
            window = view.window()
            if window is not None:
                window.focus_view(view)         # brought forward (L13)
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
        while the panel is shown, else at its next showing (C26); links
        lose their href until then (U16)."""
        self.anchor = None
        self.previewed = False
        if shown(self.window):
            self.relist()
        else:
            self.stale = True
            self._redraw_links()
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
            self._redraw_links()
            self._say()
            return
        index = self.row_at_caret()
        self.keep = (self.rows[index].page, self.rows[index].ordinal) \
            if index is not None else None
        self.n_pages = viewer.n_pages()
        self.width = len("p. %d:" % max(1, self.n_pages))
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
        for phantom_id in list(self.links.values()) + [self.head_id,
                                                       self.foot_id]:
            if phantom_id is not None:
                panel.erase_phantom_by_id(phantom_id)
        for batch in range(1, self.batches + 1):
            panel.erase_regions(REGION_PREFIX + str(batch))
        self.links, self.sources, self.waiting = {}, {}, set()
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

    # -- links (8)

    def link_state(self, viewer):
        """None when a link column is drawn and may be looked up; else
        "no sidecar" (S1: no column, no note), "no tool" (the note), or
        "waiting" (reads closed: lookups wait)."""
        if viewer is None or not viewer.sync_usable():
            return "no sidecar"
        if V.synctex_tool() is None:
            return "no tool"
        if not viewer.reads_open:
            return "waiting"
        return None

    def visible_rows(self):
        region = self.panel.visible_region()
        first = self.panel.rowcol(region.begin())[0] - self.FIRST_ROW_LINE
        last = self.panel.rowcol(region.end())[0] - self.FIRST_ROW_LINE
        return [index for index in range(max(0, first),
                                         min(len(self.rows), last + 1))]

    def _links_tick(self):
        """S2: rows on screen with no answer are queued, top first, one
        lookup at a time; a row scrolled away before its turn is dropped."""
        if self.stale or self.inert or not self.rows:
            return
        viewer = self.viewer()
        why = self.link_state(viewer)
        if why == "no sidecar":
            return
        if why == "no tool":
            if "tool" not in self.notes:
                self.notes["tool"] = ("  (no source links: the synctex tool "
                                      "was not found)")
                self._say()
            return
        visible = self.visible_rows()
        on_screen = set(visible)
        for index in sorted(self.waiting - on_screen):
            if index != self.asked:
                self.waiting.discard(index)
                self._erase_link(index)
        if self.sub is None \
                or viewer.list_subscription(self.token) is not self.sub:
            return                  # a carried list not adopted yet
        for index in visible:
            if index not in self.sources and index not in self.waiting:
                self.waiting.add(index)
                self._draw_link(index)
        if self.asked is not None and self.asked_under != (viewer,
                                                           viewer.doc_gen):
            # The Viewer drops an answer read under another version (a
            # Reload of the same file moves doc_gen) or another Viewer (a
            # hand-over): the row is asked again, never waited on for good
            # (review 3, 1).
            self.asked = None
        if self.asked is not None or why == "waiting":
            # Reads closed: no lookup (the sidecar may be the next
            # build's); a declined tab's rows say "source after a Reload".
            return
        for index in visible:
            if index in self.waiting and index not in self.sources:
                self._ask(viewer, index)
                return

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
            self.sources[index] = answer
            if answer[0] == "source" and answer[4] \
                    and "stale" not in self.notes:
                self.notes["stale"] = self._stale_note(viewer)
                self._redraw_links()
                self._say()
            else:
                self._draw_link(index)

        why = viewer.source_of_hit(self.token, row, done)
        if why is not None:
            self.asked = None

    def _stale_note(self, viewer):
        """How far the sidecar is behind the build the rows come from (the
        Viewer's built_ns: our own marks save is no build, S11)."""
        try:
            behind = V.synctex.staleness(
                viewer.path, viewer.sync_sidecar,
                V.build_time(viewer.path, viewer))[1]
        except (OSError, TypeError):
            behind = 0.0
        return ("  (SyncTeX data is %s older than the PDF -- links may be "
                "off; rebuild it)" % V._duration(max(0.0, behind)))

    def _labels_follow(self):
        """A found link's label says `(build of ...)` outside `claimed`,
        and not inside it: redrawn at the state's edge, both ways (T18)."""
        viewer = self.viewer()
        claimed = viewer is not None and viewer.reading_state() is None
        if claimed != self.claimed:
            self.claimed = claimed
            if self.sources or self.waiting:
                self._redraw_links()

    def _redraw_links(self):
        for index in list(self.links):
            if index in self.sources or index in self.waiting:
                self._draw_link(index)
            else:
                self._erase_link(index)

    def _erase_link(self, index):
        phantom_id = self.links.pop(index, None)
        if phantom_id is not None:
            self.panel.erase_phantom_by_id(phantom_id)

    def link_html(self, index):
        """The link column's phantom of row `index`: the 24 px gap on a
        wrapper outside the <a>, so the hand stays on the label (S8);
        colours var(--...) only (S10); the label and the title escaped
        (S3); no href on rows that cannot follow (S7)."""
        gap = "padding-left: %dpx" % LINK_GAP_PX
        answer = self.sources.get(index)
        viewer = self.viewer()
        if answer is None:
            declined = viewer is not None and \
                viewer.reading_state() == "changed"
            text = "source after a Reload" if declined else "…"
            return ('<body id="pdfpane-matches-link"><span style="%s; '
                    'color: %s">%s</span></body>' % (gap, DIM, text))
        if answer[0] != "source":
            return ('<body id="pdfpane-matches-link"><span style="%s; '
                    'color: %s" title="%s">no source</span></body>'
                    % (gap, DIM, _escape(answer[1])))
        _kind, path, line, _column, _stale = answer
        # Either separator: a Windows path read on any platform (S3).
        label = "%s:%d" % (listing._base(path), line)
        title = "%s, line %d" % (path, line)
        claimed = viewer is not None and viewer.reading_state() is None
        built = self.identity.built
        if not claimed and built is not None:
            when = _when(built)
            label += " (build of %s)" % when
            title = ("%s: line %d in the build of %s; your edits since may "
                     "have moved it" % (path, line, when))
        style = ' style="color: %s"' % DIM if "stale" in self.notes else ""
        if self.stale or self.inert:
            return ('<body id="pdfpane-matches-link"><span style="%s; '
                    'color: %s" title="%s">%s</span></body>'
                    % (gap, DIM, _escape(title), _escape(label)))
        return ('<body id="pdfpane-matches-link"><span style="%s">'
                '<a href="src/%d" title="%s"%s>%s</a></span></body>'
                % (gap, index, _escape(title), style, _escape(label)))

    def _draw_link(self, index):
        self._erase_link(index)
        start = self.starts[index]
        end = start + len(self.panel.substr(self.panel.line(start)))
        self.links[index] = self.panel.add_phantom(
            LINK_KEY, sublime.Region(end), self.link_html(index),
            sublime.LAYOUT_INLINE,
            sublime._live(self.navigate, lambda *_a: sublime.say_late()))

    def navigate(self, href):
        """A press on a link: the .tex at its line, as inverse search opens
        it (`_inverse_done`). Reads nothing of the PDF, in every reads
        state (C27, T18)."""
        if self.retired or self.stale or self.inert \
                or not href.startswith("src/"):
            return
        try:
            index = int(href[4:])
        except ValueError:
            return
        answer = self.sources.get(index)
        if answer is None or answer[0] != "source":
            return
        _kind, path, line, column, _stale = answer
        self.window.open_file("%s:%d:%d" % (path, line, column),
                              sublime.ENCODED_POSITION)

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
        # status, so the labels follow it here as well (T18).
        self._labels_follow()
        if self.anchor is not None and self.previewed:
            view = self.pdf_view()
            if view is not None and self.preview_at is not None and max(
                    abs(a - b) for a, b in zip(view.viewport_position(),
                                               self.preview_at)) > MOVED_PX:
                self.leaving()
        if is_shown:
            self._links_tick()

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
                         list(self.links.values()) + [self.head_id,
                                                      self.foot_id]
                         if phantom_id is not None],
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
        }

    @classmethod
    def carried(cls, window, panel, data):
        """The List the generation before drew in `panel`, rebuilt: its
        rows and links kept, its phantoms erased by id and drawn again
        (their on_navigate is the old generation's, T11)."""
        self = cls.__new__(cls)
        cls._blank(self, window, data)
        self.panel = panel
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
        self.drawn = True
        for index in self.sources:
            self._draw_link(index)
        self._say()
        return self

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
        self.sub = None
        self.rows, self.starts, self.batches = [], [], 0
        self.status = None
        self.queued, self.drawn, self.retired, self.busy = [], False, False, \
            False
        self.anchor, self.previewed, self.preview_at = None, False, None
        self.last_row, self.armed = None, False
        self.stale = self.inert = False
        self.keep = None
        self.head_id = self.foot_id = None
        self.links, self.sources, self.waiting = {}, {}, set()
        self.asked = None
        self.asked_under = None
        self.notes = {}
        self.claimed = None
        self.front_note = None
        self.header = ""
        self.generation = 0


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
    for key in (HEAD_KEY, FOOT_KEY, LINK_KEY):
        try:
            panel.erase_phantoms(key)
        except Exception:
            pass
    batch = 1
    while panel.get_regions(REGION_PREFIX + str(batch)):
        panel.erase_regions(REGION_PREFIX + str(batch))
        batch += 1


# -- the tick ----------------------------------------------------------------

def listing_now():
    """Is any panel list open? Asked by the Viewers' poll, on the async
    thread, before it hands `tick` to the UI thread."""
    return bool(_LISTS)


def tick():
    """Every list's tick, on the UI thread, at the Viewers' own poll (every
    `poll_ms`, 120 by default): the links, the stale panel shown, the
    viewport moved (List.tick)."""
    for lst in list(_LISTS.values()):
        try:
            lst.tick()
        except Exception:
            traceback.print_exc()


# -- what pdfpane.py's listener and commands call ------------------------------

def selection_modified(view):
    lst = list_of(view)
    if lst is not None:
        lst.selection_moved()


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
        lst.leaving()


def follow(view):
    lst = list_of(view)
    if lst is not None:
        lst.follow()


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
    window.focus_view(target)

    def run():
        if window_command:
            window.run_command(command, args or {})
        else:
            target.run_command(command, args or {})
    sublime.set_timeout(run, 0)


def view_closed(view):
    """A PDF view closed (on_close): a list asked from it moves to another
    view of its buffer in the same window, or its panel is destroyed once
    the window shows none (L14, C2)."""
    for lst in list(_LISTS.values()):
        if lst.pdf_view_id != view.id():
            continue
        other = next((candidate for candidate in lst.window.views()
                      if candidate.id() != view.id()
                      and candidate.id() not in V.CLOSED
                      and candidate.buffer_id() == lst.buffer_id), None)
        if other is not None:
            lst.pdf_view_id = other.id()
        else:
            lst.retire(destroy=True)


def window_closed(window):
    """A window closing: its list lets go of its Viewer."""
    lst = _LISTS.get(window.id())
    if lst is not None:
        lst.retire(destroy=False)


def carry_out():
    """Every panel list, as plain data (C34): the next generation draws
    them again in the same panels."""
    out = {}
    for window_id, lst in _LISTS.items():
        if lst.panel is None or lst.retired:
            continue
        try:
            out[str(window_id)] = lst.carry()
        except Exception as e:
            print("PdfPane: the reload could not carry the Find All list "
                  "(%s)" % e)
    return out


def carry_in(carry):
    """At plugin_loaded: each window's list rebuilt in its panel; a panel
    of ours with no carried list is destroyed, so the switcher keeps no
    empty entry (L16)."""
    _CARRIED.clear()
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


def shutdown():
    """The generation stops: no List acts any more (matches carries them
    first, carry_out)."""
    for lst in _LISTS.values():
        lst.retired = True
    _LISTS.clear()

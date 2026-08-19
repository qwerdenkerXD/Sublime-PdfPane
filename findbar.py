"""PdfPane's own find bar: a panel that carries its own controls.

Sublime's find panel cannot be adapted. Its buttons -- Find All, In
Selection, regex, whole word, preserve case -- mean nothing over a buffer
holding one line per page, and there is no API that reaches panel chrome to
hide, grey or relabel any of them. There is no button in the API at all, in
a panel or anywhere else: the only clickable thing a package can draw is
minihtml.

So the bar is built rather than adopted, and it carries exactly the controls
this viewer supports. Four things had to be true for that to be possible,
none of them derivable, all four measured in the editor on 2026-08-19 by
section 14 of the self-check (Windows, build 4200):

  1. a panel view accepts a phantom at all;
  2. the panel gives a LAYOUT_BLOCK phantom room to draw;
  3. a press on an <a> inside it is delivered to on_navigate;
  4. the panel stays open under the press, and the caret stays where it was.

The fourth is the one that decides the design, and it follows from a fact
measured back in M4: a press landing on a phantom reaches neither a mousemap
nor Sublime's own focus handling. That is why an output panel survives being
clicked -- and it is why this is an output panel rather than the one-line
input widget, which is dismissed the moment focus moves and was never
pressed.

`find_bar` turns it off, because every one of those four facts was measured
on one platform and one build.
"""

import sublime

from . import viewer as V

PANEL = "pdfpane_find"
SHOW = "output.%s" % PANEL

# Per window, because the panel is. {window id: FindBar}
_BARS = {}

# Keystrokes coalesce into one search. Every keystroke starting a search
# would queue an XML fetch per candidate page, and the measured cost of one
# is 0.117 s -- so a five-letter word typed at speed is five searches racing
# and four of them wasted.
TYPE_MS = 180

# The controls, in the order they are drawn. Only what the viewer can
# actually do: there is no case toggle because fold() lowercases
# unconditionally, no regex because search_page matches literally, and no
# "find all" because a total means reading the text of every page that might
# match -- which for a common word is the whole document.
_CONTROLS = (
    ("prev", "◀", "previous match (shift+enter)"),
    ("next", "▶", "next match (enter)"),
    ("close", "✕", "close (escape)"),
)


def bar_for(window, create=False):
    if window is None:
        return None
    bar = _BARS.get(window.id())
    if bar is None and create:
        bar = _BARS[window.id()] = FindBar(window)
    return bar


def close_for(window):
    bar = _BARS.pop(window.id(), None) if window is not None else None
    if bar is not None:
        bar.close()


def forget_view(view):
    """A PdfPane tab is going away; take its bar with it."""
    for bar in list(_BARS.values()):
        if bar.target_id == view.id():
            bar.close()


def wanted():
    return bool(V.settings().get("find_bar", True))


class FindBar:

    def __init__(self, window):
        self.window = window
        self.panel = None
        self.phantoms = None
        self.target_id = None
        self.status = ""
        self.gen = 0

    # -- lifecycle ---------------------------------------------------------

    def open(self, view, viewer):
        self.target_id = view.id()
        panel = self.window.create_output_panel(PANEL, unlisted=True)
        self.panel = panel
        s = panel.settings()
        # The context every key binding of the bar hangs on. Sublime picks a
        # binding by the focused view's settings, and the focused view here
        # is the panel, not the PDF tab -- so setting.pdf_pane would not
        # match and enter would insert a newline into the query.
        s.set("pdf_pane_find_panel", True)
        s.set("gutter", False)
        s.set("line_numbers", False)
        s.set("word_wrap", False)
        s.set("scroll_past_end", False)
        s.set("draw_indent_guides", False)
        s.set("highlight_line", False)
        s.set("draw_white_space", "none")
        s.set("auto_complete", False)
        s.set("spell_check", False)
        panel.set_read_only(False)
        panel.assign_syntax("Packages/Text/Plain text.tmLanguage")

        previous = viewer.search.query if viewer.search else ""
        panel.run_command("pdf_pane_replace", {"text": previous})
        self.window.run_command("show_panel", {"panel": SHOW})
        self.window.focus_view(panel)
        panel.sel().clear()
        panel.sel().add(sublime.Region(0, panel.size()))
        self.status = viewer.view.get_status("pdfpane_find")
        # Every later status line -- "searching page 12...", "no matches",
        # the one the walk writes when it lands -- arrives asynchronously,
        # long after the keystroke. Without this the bar would show the
        # answer to the previous question.
        viewer.status_sink = self.refresh
        self.draw()

    def close(self):
        _BARS.pop(self.window.id(), None)
        viewer = self.viewer()
        if viewer is not None and viewer.status_sink == self.refresh:
            viewer.status_sink = None
        self.phantoms = None                # its phantoms go with it
        if self.window.active_panel() == SHOW:
            self.window.run_command("hide_panel", {"panel": SHOW})
        self.window.destroy_output_panel(PANEL)
        self.panel = None
        target = self.target()
        if target is not None:
            self.window.focus_view(target)

    def is_open(self):
        return (self.panel is not None and self.panel.is_valid()
                and self.window.active_panel() == SHOW)

    # -- the tab it belongs to --------------------------------------------

    def target(self):
        for view in self.window.views():
            if view.id() == self.target_id:
                return view
        return None

    def viewer(self):
        view = self.target()
        return V.for_view(view) if view is not None else None

    # -- the query ---------------------------------------------------------

    def query(self):
        if self.panel is None or not self.panel.is_valid():
            return ""
        # One line, whatever arrives. A paste can carry newlines and the
        # panel is a real buffer, so it would happily hold them.
        text = self.panel.substr(sublime.Region(0, self.panel.size()))
        return text.split("\n", 1)[0]

    def typed(self):
        """The panel changed. Coalesce, then search."""
        self.gen += 1
        gen = self.gen
        sublime.set_timeout(lambda: self._search(gen), TYPE_MS)

    def _search(self, gen):
        if gen != self.gen or not self.is_open():
            return
        viewer = self.viewer()
        if viewer is None:
            return self.close()
        text = self.query()
        whole = self.panel.substr(sublime.Region(0, self.panel.size()))
        if whole != text:                   # a pasted newline, taken back out
            self.panel.run_command("pdf_pane_replace", {"text": text})
        self.refresh(viewer.start_search(text))

    def step(self, forward=True):
        viewer = self.viewer()
        if viewer is None:
            return self.close()
        if viewer.search is None or viewer.search.query != self.query():
            # Enter before the coalescing timer fired, which is what happens
            # to anyone who types and presses enter in one motion.
            self.gen += 1
            return self.refresh(viewer.start_search(self.query()))
        self.refresh(viewer.step_search(1 if forward else -1))

    # -- drawing -----------------------------------------------------------

    def refresh(self, status=None):
        if status is not None:
            self.status = status
        if self.is_open():
            self.draw()

    def pressed(self, href):
        what = href.split("/")[-1]
        if what == "next":
            self.step(True)
        elif what == "prev":
            self.step(False)
        elif what == "close":
            viewer = self.viewer()
            if viewer is not None:
                viewer.clear_search()
            self.close()

    def draw(self):
        if self.panel is None or not self.panel.is_valid():
            return
        if self.phantoms is None:
            self.phantoms = sublime.PhantomSet(self.panel, "pdfpane_findbar")
        end = self.panel.size()
        self.phantoms.update([sublime.Phantom(
            sublime.Region(end, end), self.html(), sublime.LAYOUT_BLOCK,
            self.pressed)])

    def html(self):
        style = ("padding:0 7px; text-decoration:none; "
                 "font-size:1.1rem; cursor:default;")
        controls = "".join(
            '<a href="pdfpane:findbar/%s" title="%s" style="%s">%s</a>'
            % (name, title, style, glyph)
            for name, glyph, title in _CONTROLS)
        status = self.status or "Find in PDF -- enter for the next match"
        return ('<body id="pdfpane" style="margin:0; padding:0;">'
                '<div style="padding:2px 4px;">%s<span style="padding-left:'
                '10px;">%s</span></div></body>'
                % (controls, _escape(status)))


def _escape(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))

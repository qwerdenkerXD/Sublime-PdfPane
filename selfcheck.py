"""PdfPane self-check -- measure, on this machine, what the design assumes.

Every load-bearing fact in this package was measured on exactly one build of
one platform (ST 4200, Windows 10, x64). minihtml's image handling is
undocumented where it matters and documented wrongly where it is documented
at all, so "images don't show up" cannot be debugged by reading. This command
turns that report into numbers we can act on.

The technique comes from the PdfSpike harness: the layout height a piece of
minihtml occupies is `view.layout_extent()[1]` before and after the phantom
exists, and the *slope* of that delta against two known image heights removes
the constant phantom chrome. Nothing here trusts a screenshot.

Sections 1-5 re-measure the four facts the viewer already depends on.
Sections 6-9 measure what has never been measured: the horizontal axis (gates
zoom past fit-width), whether `text-align:center` survives a shrink-wrapping
LAYOUT_BLOCK, whether a `position:relative` overlay can be free of layout
height (gates on-page search highlighting), and what a thousand phantoms
actually cost -- the existing 0.2 ms/page figure is an empty->8 measurement
extrapolated 1000x.

Phantom layout is not synchronous. Every measurement is therefore a step in
an async chain with a settle delay, never a straight-line function.
"""

import os
import struct
import sys
import tempfile
import time
import zlib

import sublime
import sublime_plugin

from . import findui
from . import overlay
from . import viewer as V
from .renderer import encode_png, png_size, solid_png

SETTLE_MS = 100         # time given to Sublime to lay a phantom out
LINES = 1000            # buffer lines in the scratch view; section 9 needs one per phantom
SCALE_SIZES = (100, 500, 1000)
HOTSPOT_SIZES = (0, 50, 200, 800)   # bands on one page: none, hits, lines, words
PROBE_H = 300           # tall enough that "loaded" cannot be confused with chrome

PASS = "PASS"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"

# Stretched by width/height attributes, exactly as a page placeholder is.
_PAGE_RGB = (63, 155, 216)              # the stand-in page
_SWATCH = solid_png(_PAGE_RGB)
_SWATCH_ALT = solid_png((216, 155, 63))
_GARBAGE = "data:image/png;base64,QUJDREVGRw=="      # valid base64, not a PNG

_keep = []              # a PhantomSet erases its phantoms when collected


def forget_phantoms():
    """Drop the probe phantom sets, erasing what they drew.

    Called from plugin_unloaded. Without it each run of the self-check left
    six PhantomSets alive for the session, and an upgrade orphaned the last
    run's phantoms with nothing left owning them.
    """
    del _keep[:]
    _WIDTH_SETS.clear()     # or a reload leaves a dead view id holding a set
    _INPUT_SETS.clear()


# ------------------------------------------------------------ PNG generation

def _stripes(w, h):
    """A w x h PNG of alternating 1px black/white rows.

    Natural size is the measurement: these are placed with no width/height
    attributes so the layout delta reports the image's own pixels. The stripes
    double as a sharpness target if anyone looks at the visual block -- shown
    1:1 they are crisp, scaled at all they turn to grey mush.
    """
    black = b"\x00" * (3 * w)
    white = b"\xff" * (3 * w)
    raw = bytearray()
    for y in range(h):
        raw += b"\x00"                          # filter type 0 (None)
        raw += black if (y & 1) else white
    return _png(w, h, 2, bytes(raw))


def _blocks(w, h, block, a, b):
    """A w x h ruler of alternating vertical blocks `block` px wide.

    Section 11 can only prove a band costs nothing; it cannot see where the
    band was painted. This turns "is it further right?" into "which blocks
    does it cover?", which someone reading the report can answer without
    knowing what they are looking at.
    """
    row = bytearray()
    for x in range(w):
        row += bytes(a if (x // block) & 1 else b)
    raw = bytearray()
    for _y in range(h):
        raw += b"\x00"                          # filter type 0 (None)
        raw += row
    return _png(w, h, 2, bytes(raw))


def _translucent(rgba):
    """A 1x1 RGBA PNG as a data: URL -- the search-highlight stand-in."""
    return encode_png(_png(1, 1, 6, bytes([0]) + bytes(rgba)))


def _png(w, h, color_type, raw):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 6)) +
            chunk(b"IEND", b""))


_BAND_RGBA = (255, 224, 0, 96)          # the stand-in search highlight
_HIGHLIGHT = _translucent(_BAND_RGBA)


def _over(rgba, rgb):
    """Source-over composite of rgba onto rgb, as #rrggbb.

    This is what makes the visual check conclusive rather than a matter of
    opinion. A translucent yellow band drawn ON a blue page is green; the
    same band drawn beside or below it, on the editor background, is a dark
    olive. Position is arguable at a glance -- "is that across or next to?"
    -- and colour is not.
    """
    a = rgba[3] / 255.0
    return "#%02x%02x%02x" % tuple(
        int(round(a * rgba[i] + (1.0 - a) * rgb[i])) for i in range(3))


def _hex_to_rgb(text, fallback=(48, 56, 65)):
    text = (text or "").lstrip("#")
    if len(text) != 6:
        return fallback
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return fallback


# ------------------------------------------------------------- URL varieties

def _probe_dir():
    path = os.path.join(tempfile.gettempdir(), "pdfpane_selfcheck")
    os.makedirs(path, exist_ok=True)
    return path


def _write_probe(png_bytes):
    """Put a PNG on disk so the file:// schemes have something to point at."""
    path = os.path.join(_probe_dir(), "probe_%d.png" % len(png_bytes))
    with open(path, "wb") as f:
        f.write(png_bytes)
    return path


def _file_url(path):
    """file:///C:/... -- the correct absolute form; a drive letter after two
    slashes parses as a hostname instead."""
    return "file:///" + path.replace("\\", "/").replace(" ", "%20").lstrip("/")


def _pathname2url(path):
    from urllib.request import pathname2url
    return "file:" + pathname2url(path)


def _resource_png():
    """Some packaged PNG we can address as res://, with its real height.

    Any image will do; we only need to know how tall it is to tell "loaded"
    from "contributed nothing but chrome".
    """
    for path in sublime.find_resources("*.png"):
        try:
            data = sublime.load_binary_resource(path)
            width, height = png_size(data)
        except Exception:
            continue
        if height >= 32 and width >= 8:
            return path, height
    return None, 0


# -------------------------------------------------------------- async plumbing

class _Steps:
    """Minimal sequencer: each step is fn(next_callback).

    A step that raises is reported and skipped rather than stranding the
    chain -- a half report from an unfamiliar platform is the whole point of
    shipping this, and that is exactly where a step is most likely to blow up.
    """

    def __init__(self, steps, on_error, done, alive):
        self.steps = steps
        self.on_error = on_error
        self.done = done
        self.alive = alive
        self.i = 0

    def start(self):
        self._next()

    def _next(self):
        if not self.alive():            # the user closed the scratch view
            return
        if self.i >= len(self.steps):
            self.done()
            return
        label, step = self.steps[self.i]
        self.i += 1
        sublime.status_message("PdfPane self-check: %s (%d/%d)"
                               % (label, self.i, len(self.steps)))
        advance = lambda: sublime.set_timeout(self._next, 0)
        try:
            step(advance)
        except Exception as e:
            self.on_error(label, e)
            advance()


class _Bench:
    """The layout height (and width) one piece of minihtml occupies.

    Measure empty, add the phantom, measure again, remove it. Three settles
    per measurement, because none of those transitions is synchronous.
    """

    def __init__(self, view):
        self.view = view
        self.ps = sublime.PhantomSet(view, "pdfpane_selfcheck_bench")

    def measure(self, html, callback):
        """callback(delta_width, delta_height) for one LAYOUT_BLOCK phantom."""
        self.ps.update([])
        self.view.set_viewport_position((0, 0), False)

        def after_clear():
            base_w, base_h = self.view.layout_extent()
            body = '<body id="pdfpane" style="margin:0; padding:0;">%s</body>' % html
            region = sublime.Region(0, 0)
            self.ps.update([sublime.Phantom(region, body, sublime.LAYOUT_BLOCK)])

            def after_add():
                w, h = self.view.layout_extent()
                self.ps.update([])
                sublime.set_timeout(
                    lambda: callback(w - base_w, h - base_h), SETTLE_MS)

            sublime.set_timeout(after_add, SETTLE_MS)

        sublime.set_timeout(after_clear, SETTLE_MS)

    def clear(self):
        self.ps.update([])


def _watch_settle(view, callback, timeout_ms=6000):
    """Poll layout_extent() until it stops moving; callback(ms, timed_out).

    ps.update() returns before Sublime has laid the phantoms out, so the call
    time alone understates what a thousand phantoms cost. Resolution is one
    poll interval, and the first stable pair wins. A timeout is reported
    rather than swallowed: a number that means "gave up" must not read as a
    measurement.
    """
    start = time.perf_counter()
    state = {"prev": None}

    def poll():
        height = view.layout_extent()[1]
        elapsed = (time.perf_counter() - start) * 1000.0
        if height == state["prev"]:
            callback(elapsed, False)
            return
        if elapsed > timeout_ms:
            callback(elapsed, True)
            return
        state["prev"] = height
        sublime.set_timeout(poll, 16)

    sublime.set_timeout(poll, 16)


# ------------------------------------------------------------------- report

class _Report:

    def __init__(self):
        self.lines = []
        self.verdicts = []              # (name, status, note)

    def h(self, text):
        self.lines += ["", text, "-" * len(text)]

    def __call__(self, text=""):
        self.lines.append(text)

    def verdict(self, name, status, note=""):
        self.verdicts.append((name, status, note))
        self.lines.append("  => %-8s %s%s" % (status, name,
                                              ("  -- " + note) if note else ""))

    def status_of(self, name):
        for got, status, _ in self.verdicts:
            if got == name:
                return status
        return UNKNOWN


def _yn(value):
    return "yes" if value else "no"


# ----------------------------------------------------------------- the check

class PdfPaneSelfcheckCommand(sublime_plugin.WindowCommand):
    """Report what PdfPane found and what minihtml actually does here.

    Instrumentation, not mitigation: it cannot fix a platform where phantoms
    refuse to show images, it can only make that fact reportable.
    """

    def run(self):
        _Check(self.window).start()


class PdfPaneProbePopupCommand(sublime_plugin.TextCommand):
    """Can a popup be placed usefully in a PdfPane tab?

    It decides the table-of-contents design. A popup is placed at a TEXT
    POINT, and in a PdfPane tab the buffer and the picture are decoupled --
    one line per page, the picture made of phantoms -- so the only anchors
    available sit at PAGE TOPS. That is precisely what is off screen when
    the reader is in the middle of a long page, and it is why the
    annotation popup was reported invisible.

    What is not known is whether a LARGE popup behaves differently: Sublime
    may clamp one into the window rather than placing it off the edge. If
    it does, a full-size popup is the cheapest table of contents available
    -- no layout model changes, no buffer changes, no group rearrangement.

    Three anchors, one press, so the answer names which to use:

        text_point(first visible page)  what the note popup used
        visible_region().begin()        what Sublime believes is on screen
        -1                              the caret, wherever it is

    Run it while scrolled INTO a page, not at a page boundary -- that is the
    case that fails.
    """

    def is_enabled(self):
        return bool(self.view.settings().get("pdf_pane"))

    def run(self, edit, anchor="visible"):
        view = self.view
        viewer = V.for_view(view)
        width, height = view.viewport_extent()
        top = view.viewport_position()[1]
        if anchor == "page" and viewer is not None:
            point = view.text_point(viewer.visible[0], 0)
            where = "text_point(page %d)" % (viewer.visible[0] + 1)
        elif anchor == "caret":
            point = -1
            where = "the caret (-1)"
        else:
            point = view.visible_region().begin()
            where = "visible_region().begin()"
        rows = "".join(
            '<div style="padding:2px 0;">%s entry %d of a table of '
            'contents</div>' % ("&nbsp;" * (4 * (i % 3)), i)
            for i in range(60))
        html = ('<body id="pdfpane-popup-probe" '
                'style="margin:0; padding:0.5rem;">'
                '<div style="padding-bottom:0.4rem;"><b>Popup probe</b> -- '
                'anchored at %s. Is this visible, and how much of it? '
                'Requested %d x %d px.</div>%s</body>'
                % (where, int(width) - 40, int(height) - 40, rows))
        view.show_popup(html, sublime.HIDE_ON_MOUSE_MOVE_AWAY, point,
                        max(200, int(width) - 40), max(200, int(height) - 40))
        line = ("PdfPane self-check: popup at %s (point %d), viewport top "
                "%.0f, extent %.0f x %.0f -- say whether it appeared, "
                "whether it was cut off, and where on the screen"
                % (where, point, top, width, height))
        print(line)
        sublime.status_message("PdfPane self-check: see the console")


class PdfPaneProbeMinimapCommand(sublime_plugin.TextCommand):
    """Do regions drawn with add_regions appear on the MINIMAP?

    This decides whether a PdfPane tab can have a document map for nothing.
    The buffer is one line per page, so line N of M sits at the same
    fraction of the minimap as page N of M does of the document -- a mark on
    a page's line is a mark at that page's position, with no arithmetic and
    no layout of ours involved.

    **It has never been seen.** `docs/PLAN.md` records that regions are
    drawn there, and the reasoning is that `HIDE_ON_MINIMAP` exists as an
    opt-OUT, so the default must be to show. That is an inference from an
    API constant, not a sighting, and this package has already shipped one
    "fix" whose whole justification was that kind of inference and which
    produced byte-identical output.

    So this draws four sets and one of them is a CONTROL that must not
    appear. If everything shows, or nothing does, the answer is not "yes":

        pages  5, 10, 15  region.bluish, default flags   expected: visible
        pages 25, 30      region.redish,  DRAW_NO_FILL   outline only?
        pages 40, 45      region.greenish, default       a second colour
        pages 60, 65      region.purplish, HIDE_ON_MINIMAP  MUST NOT SHOW

    Open a document of at least 70 pages, make sure the minimap is on
    (View > Show Minimap), and run this. Then say, for each set, whether
    marks appear on the minimap and whether they carry the colour. The
    control is the one that decides it: if the purple set appears too, then
    what is on screen is not being governed by the flag and none of the rest
    means anything.

    `PdfPane: Probe the minimap (clear)` takes them off again.
    """

    #: Sublime ships these scopes in every ST4 colour scheme, so a mark
    #: took the reader's own theme rather than a colour of ours. Since
    #: step 4 of the native find plan a PDF tab wears PdfPane's generated
    #: scheme (scheme.py), which has no rule for any of them: what colour
    #: they come out in there has not been looked at.
    #:
    #: Positions are FRACTIONS of the document, not page numbers. They were
    #: page numbers, and on a document shorter than 70 pages the last two
    #: sets were skipped -- including the control -- so the first run of
    #: this came back "all show on the minimap" with the one set that could
    #: have disproved it never drawn. A probe whose control silently does
    #: not run is worse than no probe.
    SETS = [("pdfpane_probe_a", "region.bluish", (0.10, 0.18), 0,
             "default flags"),
            ("pdfpane_probe_b", "region.redish", (0.35, 0.42),
             sublime.DRAW_NO_FILL, "DRAW_NO_FILL"),
            ("pdfpane_probe_c", "region.greenish", (0.60, 0.68), 0,
             "a second colour"),
            ("pdfpane_probe_d", "region.purplish", (0.85, 0.93),
             sublime.HIDE_ON_MINIMAP, "HIDE_ON_MINIMAP -- the control")]

    def is_enabled(self):
        return bool(self.view.settings().get("pdf_pane"))

    def run(self, edit, clear=False):
        view = self.view
        for key, _scope, _pages, _flags, _note in self.SETS:
            view.erase_regions(key)
        if clear:
            print("PdfPane self-check: minimap probe regions erased")
            return sublime.status_message("PdfPane self-check: cleared")

        viewer = V.for_view(view)
        pages = viewer.n_pages() if viewer else 0
        if pages < 8:
            return sublime.status_message(
                "PdfPane self-check: %d pages is too few to tell four sets "
                "apart on a minimap -- open a longer document" % pages)
        report = ["PdfPane self-check: minimap probe -- %d pages, %d buffer "
                  "lines" % (pages, view.rowcol(view.size())[0] + 1)]
        for key, scope, fractions, flags, note in self.SETS:
            wanted = sorted({max(1, min(pages, int(round(f * pages))))
                             for f in fractions})
            # One character: the page line's first -- its newline, or on the
            # line holding the find panel's suffix, the space in front of
            # it. The lines are empty since 2026-09-13, one of them but for
            # that line, and view.line() of an empty line is an empty
            # region, which draws nothing -- control included, so every
            # set would read "does not show". DRAW_EMPTY would draw it as a
            # bar, fill or no fill, and lose the DRAW_NO_FILL question.
            # Every wanted page has a newline after it: the last fraction
            # is 0.93, and fewer than 8 pages were refused above.
            regions = [sublime.Region(pt, pt + 1)
                       for pt in (view.text_point(p - 1, 0) for p in wanted)]
            view.add_regions(key, regions, scope, "", flags)
            report.append("  %-16s pages %s  (%s)"
                          % (scope, ", ".join(str(p) for p in wanted), note))
        report.append("Every set is drawn -- none can be skipped now, which "
                      "is what made the first run of this inconclusive.")
        report.append("Look at the MINIMAP, not the page. Which sets appear,"
                      " and in colour? The HIDE_ON_MINIMAP set must NOT.")
        print("\n".join(report))
        sublime.status_message("PdfPane self-check: see the console")


class PdfPaneProbeInputPhantomCommand(sublime_plugin.WindowCommand):
    """Can a find input carry a phantom -- ours, or Sublime's own?

    Run it with a find UI open. It finds whichever input is up, measures the
    view, puts two phantoms in it, and measures again.

    Why it matters. The `Prompt` docstring records what the one-line input
    cost: "What is lost with the panel is the clickable previous/next, and
    there is nowhere left to put them: the API has no button, and minihtml
    needs a surface." A view IS a surface -- and both inputs are views, as
    the context menu appearing on them proved. If a phantom lands in one,
    the prompt can carry working controls of its own.

    Two layouts, because they answer different questions. LAYOUT_BLOCK puts
    the phantom on its own line, which would make a one-line prompt two
    lines -- and "the one-line input field is good, the panel is not" was
    the judgement that produced the current UI, so a block phantom is
    probably a no even if it works. LAYOUT_INLINE would sit it beside the
    query on the same line, which is the shape that would actually be worth
    having.

    Sublime's own panel is measured too, but with a caveat worth saying out
    loud before anyone gets excited: its dead buttons cannot be hidden --
    nothing reaches panel chrome -- so controls of ours there would sit
    NEXT to three inert ones, which may well look worse than the panel does
    now.

    EXTENDED 2026-09-08, on two questions he asked from the editor after the
    input panel turned out not to grow with its text:

    * **Can a phantom go in the prompt's LABEL?** Almost certainly not, and
      `at=` cannot even try -- a phantom needs a Region in a buffer, and the
      caption is not in one. Every run now prints `_buffer_readout`, which
      says so directly rather than by inference: a long caption over an
      EMPTY buffer means the caption is drawn by the panel container.
    * **Can a phantom sit on the LEFT while typing happens to its right?**
      `at="start"` anchors at Region(0, 0) instead of at the end. This is
      the more interesting one: everything so far anchored at the end, and
      the M7 design note complains that the phantom "has to be re-placed as
      the query changes". Offset 0 never moves. Whether it HOLDS there once
      the reader types is what `recheck=True` reports -- along with where a
      click to the right of it actually lands.

    So the three modes are: draw one (`at`), and ask where it ended up
    (`recheck`), which takes a second press after typing because no single
    press can watch the reader type.
    """

    def run(self, layout="inline", at="end", recheck=False, surface="prompt"):
        widget, which = _live_widget(self.window, surface)
        if widget is None:
            return sublime.status_message(
                "PdfPane: open %s first (ctrl+f in a PDF tab), then run this"
                % ("PdfPane's own find prompt" if surface == "prompt"
                   else "a find input"))

        if recheck:
            return self._recheck(widget, which)

        before = widget.layout_extent()
        # WHERE the phantom hangs, which is the 2026-09-08 question.
        #
        # Everything so far anchored at the END of the text, and the M7
        # design note complains about exactly that: "the phantom hangs off a
        # region at the end of the widget's text, so it has to be re-placed
        # as the query changes." Region(0, 0) never moves. If an inline
        # phantom holds there with the query to its right, the re-placing
        # goes away -- that would be BETTER than the design already
        # recorded, not a consolation prize, which is why it is worth a
        # press before anyone builds the chips.
        pressed = []

        def clicked(href):
            pressed.append(href)
            print("PdfPane self-check: input phantom CLICK %s" % href)
            sublime.status_message("PdfPane self-check: the control answered")

        control = ('<body id="pdfpane" style="margin:0; padding:0;">'
                   '<a href="pdfpane:probe/%s">'
                   '<img src="%s" width="24" height="14"></a></body>')
        # ONE at a time, USUALLY. The first version drew both layouts at
        # once, and a LAYOUT_BLOCK phantom grows the panel by itself --
        # which hid the only thing that actually needed measuring, whether
        # INLINE alone leaves the prompt one line tall. Two controls in one
        # measurement measure neither.
        #
        # `at="both"` is the deliberate exception, added 2026-09-08 when he
        # asked whether a control could sit at each END with the query typed
        # between them. There the two together ARE the measurement: the left
        # one is known to hold at offset 0 under typing, so the question is
        # only what the right one does beside it. Different colours so the
        # console and the screen agree about which is which.
        kinds = {"inline": (sublime.LAYOUT_INLINE, _HIGHLIGHT),
                 "block": (sublime.LAYOUT_BLOCK, _SWATCH)}
        if layout not in kinds:
            layout = "inline"
        mode, image = kinds[layout]
        if at == "both":
            spots = [(0, "left", _HIGHLIGHT),
                     (widget.size(), "right", _SWATCH_ALT)]
        elif at == "start":
            spots = [(0, "left", image)]
        else:
            spots = [(widget.size(), "right", image)]
        # One set per widget, kept and reused -- a fresh PhantomSet with an
        # existing key does NOT erase the previous one's phantoms, so this
        # used to stack. Found in the width probe on 2026-09-08.
        ps = _INPUT_SETS.get(widget.id())
        if ps is None:
            ps = _INPUT_SETS[widget.id()] = sublime.PhantomSet(
                widget, "pdfpane_selfcheck_input")
            _keep.append(ps)
        ps.update([sublime.Phantom(sublime.Region(off, off),
                                   control % (side, img), mode, clicked)
                   for off, side, img in spots])

        def measure():
            after = widget.layout_extent() if widget.is_valid() else None
            report = [
                "PdfPane self-check: input phantom probe",
                "  surface            %s" % which,
                "  layout             %s (%s)"
                % (layout, "light band" if layout == "inline" else "blue"),
                "  anchored at        %s -- %r"
                % (at, [(side, off) for off, side, _ in spots]),
                "  element            %r"
                % (widget.element() if hasattr(widget, "element") else "?"),
                "  layout_extent      %r -> %r" % (before, after),
                "  phantoms accepted  %d"
                % (len(widget.query_phantoms([]))
                   if hasattr(widget, "query_phantoms") else -1),
            ]
            report += _buffer_readout(widget)
            report += [
                "",
                "  Now look at the input, and report:",
                "    1. is anything drawn in it at all?",
                "    2. INLINE: is it on the SAME LINE as what you type,",
                "       and is the input still one line tall?",
                "    3. click whatever appeared -- does the console print",
                "       'input phantom CLICK'?",
                "    4. can you still type, and does enter still walk?",
            ]
            if at == "start":
                report += [
                    "",
                    "  And the three things a LEFT anchor has to survive:",
                    "    5. does the phantom PUSH your text to the right, or",
                    "       is it drawn over it?",
                    "    6. type a few characters, then run the same command",
                    "       with `recheck` -- does the phantom's region stay",
                    "       at (0, 0), or did the insertion push it along?",
                    "    7. click BETWEEN two characters to the right of it",
                    "       and run `recheck` again: does sel() report the",
                    "       offset you clicked, or is it off by the phantom?",
                ]
            elif at == "both":
                report += [
                    "",
                    "  BOTH: light band on the left, ORANGE on the right.",
                    "    5. is your query drawn BETWEEN them, on one line?",
                    "    6. type a few characters, then `recheck`. The left",
                    "       is known to hold at (0, 0). Does the right one",
                    "       follow the end of the text, or stay where it",
                    "       was -- which would leave it INSIDE the query?",
                    "    7. and does it slide visibly as you type? That is",
                    "       the real question for chips, not whether it is",
                    "       possible: a control that moves while you type is",
                    "       worse than one that sits still.",
                    "    8. click each one -- the console should print",
                    "       'CLICK pdfpane:probe/left' and '.../right'.",
                ]
            print("\n".join(report))

        sublime.set_timeout(measure, 300)

    def _recheck(self, widget, which):
        """Where did the phantom end up, and where does a click land?

        The half a single press cannot answer. A phantom at Region(0, 0) is
        only useful if it STAYS there once the reader types -- an insertion
        at the anchor could push it along, which would leave the M7 design
        note's complaint exactly where it was -- and only if a click to its
        right still maps to the offset the reader aimed at.
        """
        regions = []
        if hasattr(widget, "query_phantoms"):
            try:
                regions = [(r.a, r.b) for r in widget.query_phantoms([])]
            except Exception:
                regions = []
        try:
            sel = [(r.a, r.b) for r in widget.sel()]
        except Exception:
            sel = []
        report = ["PdfPane self-check: input phantom RECHECK",
                  "  surface            %s" % which,
                  "  phantom regions    %r" % (regions,),
                  "  selection          %r" % (sel,),
                  "  layout_extent      %r" % (widget.layout_extent(),)]
        report += _buffer_readout(widget)
        report += [
            "",
            "  Read it as: a region still at (0, 0) means a LEFT anchor",
            "  HOLDS under typing, and a control there never needs",
            "  re-placing. A second region that is no longer at the end of",
            "  the buffer is a RIGHT anchor that did not follow the text --",
            "  it is now sitting inside the query, and would have to be",
            "  re-placed on every on_change (Prompt.typed already coalesces",
            "  at TYPE_MS = 180, so the hook exists; the cost is that the",
            "  control visibly slides while you type).",
            "  buffer size is where the end IS, for comparison.",
        ]
        print("\n".join(report))


# What §08 item 5 of the 2026-08-28 UX review left open, and both answers
# are one press each. They are here rather than in the self-check's numbered
# sections because both need a surface the self-check cannot conjure: a
# panel that is actually up, and a key the reader actually presses.

_WIDTH_SEEN = {}        # cell px -> layout_extent, so two runs can be compared
_WIDTH_SETS = {}        # view id -> the PhantomSet, so a re-run REPLACES
_INPUT_SETS = {}        # the same, for the input-phantom probe


def _live_widget(window, surface="prompt"):
    """Whichever input is up -- **PdfPane's own prompt first**.

    The order matters and the first version had it backwards, which is why
    every measurement on 2026-09-08 reported "Sublime's find panel" when the
    surface being developed for is ours. Two reasons it was wrong:

    * `findui.find_widget` only ever returns SUBLIME's panel -- its
      `is_find_widget` gate matches `element()` of "find:input" /
      "incremental_find:input", and our prompt is "input:input".
    * and `_WIDGETS` is **sticky**. It is filled when a find widget is
      activated and cleared only when the window closes, so it keeps
      answering with Sublime's panel long after the reader dismissed it. A
      probe could therefore measure a panel that is not even on screen.

    `Prompt.widget` has neither problem: `release()` sets it to None on
    every close route, so a non-None one is genuinely open.

    `surface` pins it -- "prompt", "native", or "any" (ours first). Pass it
    when a measurement needs to say WHICH surface it is about, which every
    measurement about the chips does: the review's judgement on Sublime's
    panel is that its dead buttons cannot be hidden, so controls of ours
    there would sit beside three inert ones. Ours has no such problem, and
    ours was what shipped by default then (`find_ui: "prompt"`, a setting
    gone since Sublime's panel became the find UI and ours its fallback).
    """
    prompt = findui.bar_for(window)
    ours = prompt.widget if prompt is not None else None
    if ours is not None and not ours.is_valid():
        ours = None
    native = findui.find_widget(window)
    if surface == "prompt":
        return (ours, "PdfPane's own prompt") if ours else (None, "")
    if surface == "native":
        return (native, "Sublime's find panel") if native else (None, "")
    if ours is not None:
        return ours, "PdfPane's own prompt"
    if native is not None:
        return native, "Sublime's find panel (stale? _WIDGETS is sticky)"
    return None, ""


def _buffer_readout(widget):
    """What is actually IN the widget's buffer, and how wide the view is.

    This is the direct form of the 2026-09-08 caption question. The growth
    probe had already answered it by accident -- an EMPTY panel under a
    45-character caption reported a layout_extent width of 8.25 px, which
    would be ~315 px if the caption were in the view -- but that is an
    inference from a number taken for something else. If `size` is 0 and
    `text` is empty while a long caption is on screen, the caption is drawn
    by the panel CONTAINER and not by this view, and a phantom has no region
    in it to hang off. That is the whole answer to "can a phantom go in the
    label".
    """
    try:
        size = widget.size()
        text = widget.substr(sublime.Region(0, size))
    except Exception:
        return ["  buffer             <unreadable>"]
    return ["  buffer size        %d" % size,
            "  buffer text        %r" % text,
            "  (a long caption with an empty buffer means the caption is",
            "   CHROME, not view, so nothing can anchor a phantom in it)"]


class PdfPaneProbePanelWidthCommand(sublime_plugin.WindowCommand):
    """Does an explicit `width` apply to an inline-block in a PANEL phantom?

    The review asked this before anything was designed on it, because a
    fixed-width column was the whole of the proposed table-of-contents row
    layout. **That consumer is gone** -- the outline ships as a quick panel,
    where `QuickPanelItem(title, annotation="p. 148")` makes Sublime draw
    the column. What is left waiting on the answer is the find prompt's mode
    chips, which are fixed-width inline-blocks by design. So this chooses a
    chip layout and its fallback (padding-only rhythm, no column); it blocks
    nothing, and saying so is the point.

    Two halves, because either alone can lie:

      * THE EYE. Three rows, each a fixed-width cell followed by text of a
        different length. If width applies, every second column starts at
        the same x and the rows read as a table. If it does not, they are
        ragged and the cell is merely as wide as what is in it.
      * THE NUMBER. Run it again with `wide` and the remembered
        layout_extent from the narrow run is printed beside the new one. If
        the two are equal, the declared width did nothing, and no amount of
        squinting at three short rows will say so as plainly.

    `inline-block` appears nowhere in shipped markup today. It needs build
    4085 and the package floor is 4107, so the open question was never
    whether it exists -- only whether it survives in a panel.

    Run it with a find input open (ctrl+f in a PDF tab).
    """

    NARROW = 40
    WIDE = 160

    def run(self, wide=False, surface="prompt"):
        widget, which = _live_widget(self.window, surface)
        if widget is None:
            return sublime.status_message(
                "PdfPane: open %s first (ctrl+f in a PDF tab), then run this"
                % ("PdfPane's own find prompt" if surface == "prompt"
                   else "a find input"))

        cell = self.WIDE if wide else self.NARROW
        before = widget.layout_extent()
        end = widget.size()

        # A background on the cell, so its real width is visible whether or
        # not the declared one took. Colours from the scheme's own variables
        # rather than literals: this is a probe, and a probe that is
        # unreadable on half the schemes measures nothing.
        rows = "".join(
            '<div style="line-height:1.1;">'
            '<span style="display:inline-block; width:%dpx; '
            'background-color:color(var(--foreground) a(0.12));">%s</span>'
            '<span>%s</span></div>' % (cell, tick, text)
            for tick, text in (("1", "one"), ("22", "twenty-two"),
                               ("333", "three hundred")))
        body = ('<body id="pdfpane" style="margin:0; padding:0; '
                'font-family:system;">%s</body>' % rows)

        # ONE PhantomSet per widget, kept and reused. A fresh one with the
        # same key does NOT erase the previous one's phantoms -- a
        # PhantomSet only owns what it put up itself, and `_keep` holds the
        # old one alive so it never collects and never erases either. So the
        # first version STACKED: running narrow then wide left two rows in
        # the panel and the second run's `before` was the first run's
        # `after`. Reported from the editor 2026-09-08, where it happened to
        # make the answer more obvious rather than less -- the two columns
        # side by side -- which is exactly how a probe defect survives.
        ps = _WIDTH_SETS.get(widget.id())
        if ps is None:
            ps = _WIDTH_SETS[widget.id()] = sublime.PhantomSet(
                widget, "pdfpane_selfcheck_width")
            _keep.append(ps)
        ps.update([sublime.Phantom(sublime.Region(end, end), body,
                                   sublime.LAYOUT_BLOCK, None)])

        def measure():
            after = widget.layout_extent() if widget.is_valid() else None
            _WIDTH_SEEN[cell] = after
            other = self.NARROW if wide else self.WIDE
            report = [
                "PdfPane self-check: panel width probe",
                "  surface        %s" % which,
                "  element        %r"
                % (widget.element() if hasattr(widget, "element") else "?"),
                "  cell width     %dpx (%s)" % (cell,
                                                "wide" if wide else "narrow"),
                "  layout_extent  %r -> %r" % (before, after),
                "  the other run  %r" % (_WIDTH_SEEN.get(other),),
            ]
            if _WIDTH_SEEN.get(other) is not None and after is not None:
                same = abs(after[0] - _WIDTH_SEEN[other][0]) < 1.0
                report.append(
                    "  VERDICT        %s"
                    % ("width is IGNORED -- both runs are the same width"
                       if same else
                       "width APPLIES -- the two runs differ"))
            else:
                report.append("  run the other one too for the verdict")
            report += [
                "",
                "  And look at it:",
                "    1. do the three rows' SECOND columns line up?",
                "       aligned = the declared width took; ragged = it did",
                "       not and the cell is only as wide as its content.",
                "    2. is the shaded cell visibly %d px?" % cell,
            ]
            print("\n".join(report))

        sublime.set_timeout(measure, 300)


class PdfPaneProbePanelGrowthCommand(sublime_plugin.WindowCommand):
    """Does the input panel's box GROW when you press shift+enter?

    The note editor is the consumer. `pdf_pane_note_here` captures a note
    with `show_input_panel`, and its caption has promised "shift+enter for a
    line break" since the newline was measured on 2026-08-27 -- but what was
    measured then is that the newline is KEPT, not that the reader can see
    the second line while typing it. If the box grows, the note editor is
    largely answered by the thing that already ships, which is the cheapest
    outcome available and the reason this is one press rather than a build.

    It opens its own input panel rather than borrowing one, so nothing has
    to be up first and no live prompt's state is disturbed.

    Both halves again. The insert is done for you, which proves whether a
    newline in the BUFFER grows the box; then you press shift+enter
    yourself, which is the only way to learn whether that key reaches the
    widget at all -- PdfPane binds shift+enter in its own find prompt, and a
    binding that leaked would swallow it here.
    """

    def run(self):
        seen = []
        # A one-slot holder rather than the local, because the callbacks are
        # handed to show_input_panel by the same statement that names the
        # widget: a call back into them before that statement finishes would
        # find the name unbound.
        held = []

        def report(label):
            widget = held[0] if held else None
            if widget is None or not widget.is_valid():
                return
            extent = widget.layout_extent()
            grew = ""
            if seen:
                grew = "   (%+.1f px tall)" % (extent[1] - seen[0][1])
            seen.append(extent)
            print("PdfPane self-check: panel growth -- %-22s %r%s"
                  % (label, extent, grew))

        widget = self.window.show_input_panel(
            "Probe -- press shift+enter twice, then enter:", "",
            lambda text: report("on done"),
            lambda text: report("after a keystroke"), None)
        held.append(widget)

        report("empty")
        print("\n".join([
            "PdfPane self-check: panel growth probe",
            "  element        %r"
            % (widget.element() if hasattr(widget, "element") else "?"),
            "  font_size      %r" % widget.settings().get("font_size"),
            "",
            "  A line is inserted for you in a moment. Then:",
            "    1. press shift+enter TWICE and watch the console -- does",
            "       the reported height grow each time?",
            "    2. and does the BOX on screen grow with it, or is the",
            "       second line simply out of sight?",
            "    3. press enter to finish.",
        ]))

        def insert():
            if not widget.is_valid():
                return
            widget.run_command("insert", {"characters": "\n"})
            report("after an inserted \\n")

        sublime.set_timeout(insert, 400)


class PdfPaneContextProbeCommand(sublime_plugin.TextCommand):
    """What a RIGHT-click carries, when it comes back through a menu.

    Section 16F measured that button 2 passes straight through a phantom:
    right-clicking a page opens Sublime's context menu, where a left click
    is swallowed. That makes `Context.sublime-menu` a real UI surface over a
    PDF -- and Cut/Copy/Paste, the three items Sublime puts there, are
    meaningless on one.

    Two things are still unknown about that route, and this answers both.

    1. Does a menu invocation carry the press's COORDINATES? `changelog.txt`
       records `modifier_keys` being added to menu event dicts at build 4107
       and says nothing about x/y. With them, a menu item can act on the
       word that was right-clicked; without them, only on the page.
    2. Which layer caught the press. `context_menu` is bound in the Default
       mousemaps as a `press_command`, so either mousemaps do see button 2
       over a phantom -- which would be a second click route -- or the menu
       is raised natively, below the mousemap layer. An event carrying a
       position is evidence for the first.

    Hidden outside a PdfPane tab, because a menu item has no context key of
    its own: is_visible() is the only gate a menu entry has.
    """

    def want_event(self):
        return True

    def is_visible(self):
        return bool(self.view.settings().get("pdf_pane"))

    def run(self, edit, event=None):
        if event is None:
            message = ("the context menu ran the command with NO event -- a "
                       "menu item cannot know where the press landed")
        else:
            # ANSWERED 2026-08-26:
            #   {'modifier_keys': {}, 'text_point': 104, 'x': 563.5, 'y': 333.5}
            # -- coordinates AND a text point, the latter unmentioned by the
            # changelog. window_to_layout gave (220.5, 18999.5) against a
            # viewport at y 18700.0, so x/y are WINDOW coordinates and the
            # conversion is exact.
            #
            # What is left is whether the two agree: `text_point` is the
            # nearest buffer position, and the buffer is one line per page,
            # so its ROW should be the page under the pointer -- and the
            # same page should fall out of the layout y through Layout.
            # Two independent routes to one answer, and Phase 1's whole
            # click design rests on the second one being right.
            lines = ["context menu event: %r" % (event,)]
            try:
                layout = self.view.window_to_layout((event["x"], event["y"]))
                lines.append("    window_to_layout  -> %r" % (layout,))
            except Exception as e:
                layout = None
                lines.append("    window_to_layout  -> unavailable (%s)" % e)
            lines.append("    viewport_position -> %r"
                         % (self.view.viewport_position(),))
            point = event.get("text_point") if hasattr(event, "get") else None
            if point is not None:
                row = self.view.rowcol(point)[0]
                lines.append("    text_point %d -> row %d -> page %d"
                             % (point, row, row + 1))
            viewer = V.for_view(self.view)
            if viewer is not None and viewer.layout is not None \
                    and layout is not None:
                # anchor_from is the shipped page lookup -- the one goto(),
                # the reopen restore and every refit already trust -- so the
                # probe measures the real arithmetic rather than a copy of it.
                page, fraction = viewer.layout.anchor_from(layout[1])
                lines.append("    layout y %.1f -> page %d, %.1f px into it "
                             "(fraction %.3f)"
                             % (layout[1], page + 1,
                                layout[1] - viewer.layout.page_top(page),
                                fraction))
            message = "\n".join(lines)
        print("PdfPane self-check: " + message)
        sublime.status_message("PdfPane self-check: see the console")


class PdfPaneMouseProbeCommand(sublime_plugin.TextCommand):
    """Does a MOUSEMAP see a press over a phantom? Bound by hand; see VERIFY.

    The record since M4 is that it does not -- *"a mouse binding (button1 in
    the setting.pdf_pane context) was tried and never fired: the phantom
    takes the press before any mousemap sees it"* -- and that is the whole
    reason the page carried a transparent anchor over every pixel, and
    therefore the whole reason the hand was everywhere.

    Two things now make it worth re-asking.

    1. A right-click over a page opens the context menu AND focuses the tab
       (16F, plus the editor 2026-08-27). So a phantom does not swallow
       mouse input as such; it swallows what minihtml handles, and minihtml
       handles button 1.
    2. When that test was run the page carried a full-page anchor, so
       minihtml always had a link under the pointer to activate. The text
       has no anchor now. A press on bare paper may fall through exactly as
       button 2 does.

    If button 1 fires here, click-to-focus needs no anchor at all: the strip
    goes, and the hand is left only where a link really is. If only button 2
    fires, we own the right-click and can focus without the menu -- or focus
    and then raise the menu ourselves.
    """

    def want_event(self):
        return True

    def run(self, edit, event=None, label=""):
        where = ""
        if event is not None:
            try:
                x, y = self.view.window_to_layout((event["x"], event["y"]))
                where = " at layout (%.1f, %.1f)" % (x, y)
            except Exception:
                where = " with no usable position"
        print("PdfPane self-check: MOUSEMAP FIRED %s%s -- event %r"
              % (label or "?", where, event))
        sublime.status_message(
            "PdfPane self-check: the mousemap fired (%s)" % (label or "?"))
        # The thing the whole question is about.
        window = self.view.window()
        if window is not None:
            window.focus_view(self.view)


class PdfPaneSelfcheckEventCommand(sublime_plugin.TextCommand):
    """What a phantom's subl: link hands to the command it runs.

    Reached only from the self-check's section 15. It prints rather than
    returns because the press happens in the editor and nothing here can
    synthesise it.
    """

    def want_event(self):
        """Opt in. Without this, Command.filter_args deletes the event
        before run() is ever called -- see sublime_plugin.py."""
        return True

    def run(self, edit, event=None):
        if event is None:
            message = ("subl: link ran the command, but NO event was passed "
                       "-- a phantom click cannot say where it landed")
        else:
            # ANSWERED 2026-08-26: the dict is
            # {'button': 1, 'modifier_keys': {'shift': True}, 'x': .., 'y': ..}
            # -- so a phantom click carries the position, the button AND the
            # held modifiers. What is left is which space x/y are in. Window
            # coordinates are the idiom everywhere else a command receives a
            # mouse event, and window_to_layout() is the conversion; printing
            # both, plus the scroll offset, lets one click say so for certain:
            # click the same spot at two different scroll positions and see
            # which of the two numbers stays put.
            view = self.view
            try:
                layout = view.window_to_layout((event["x"], event["y"]))
            except Exception as e:
                layout = "window_to_layout raised %s" % e
            message = ("subl: link event: %r\n"
                       "    window_to_layout -> %r\n"
                       "    viewport_position -> %r  layout_extent -> %r"
                       % (event, layout, view.viewport_position(),
                          view.layout_extent()))
        print("PdfPane self-check: " + message)
        sublime.status_message("PdfPane self-check: see the console")


class _Check:

    def __init__(self, window):
        self.window = window
        self.r = _Report()
        self.view = window.new_file()
        self.view.set_name("PdfPane self-check (measuring)")
        self.view.set_scratch(True)
        s = self.view.settings()
        s.set("word_wrap", False)               # or the horizontal axis cannot grow
        s.set("gutter", False)
        s.set("scroll_past_end", False)
        s.set("draw_white_space", "none")
        self.view.run_command("append", {"characters": "\n".join(
            ["%04d" % i for i in range(LINES)])})
        self.bench = _Bench(self.view)

        self.vw, self.vh = self.view.viewport_extent()
        self.base_w = self.view.layout_extent()[0]
        self.slope = 0.0                        # layout units per image pixel
        self.chrome = 0.0                       # constant per-phantom overhead
        self.make_url = None                    # png bytes -> a src that loads
        self.h_grew = None                      # section 6 gates section 7

    def start(self):
        # Backend discovery is several subprocesses; wait for the cached
        # result rather than starting a second one on the UI thread.
        V.with_backend(self._go)

    def _go(self):
        _Steps([("environment", self.step_env),
                ("url schemes", self.step_schemes),
                ("pixel mapping", self.step_scale),
                ("box reservation", self.step_reserve),
                ("scroll drift", self.step_drift),
                ("horizontal axis", self.step_horizontal),
                ("centering", self.step_center),
                ("overlay", self.step_overlay),
                ("phantom scaling", self.step_scaling),
                ("overlay density", self.step_hotspots),
                ("band placement", self.step_bandx)],
               self._step_failed, self.finish, self.view.is_valid).start()

    def _step_failed(self, label, error):
        self.r("")
        self.r("  step raised %s: %s" % (type(error).__name__, error))
        self.r.verdict(label, UNKNOWN, "the measurement itself failed")

    # -- 1 ----------------------------------------------------------------

    def step_env(self, nxt):
        r = self.r
        view = self.view
        r.h("1. Environment")
        r("Sublime Text      %s (%s %s)" % (sublime.version(), sublime.platform(),
                                            sublime.arch()))
        r("plugin host       Python %s" % sys.version.split()[0])
        # ui_info() carries the display scale, which is the first thing to
        # suspect if image pixels stop mapping 1:1 (4.0 only).
        info = getattr(sublime, "ui_info", None)
        r("ui_info           %s" % (info() if info else "<not available>"))
        self.vw, self.vh = view.viewport_extent()
        r("viewport_extent   %.1f x %.1f layout units" % (self.vw, self.vh))
        r("em_width          %.3f" % view.em_width())
        r("line_height       %.3f" % view.line_height())
        self.base_w, base_h = view.layout_extent()
        r("layout_extent     %.1f x %.1f (buffer only, no phantoms)"
          % (self.base_w, base_h))
        # Zipped or unpacked decides whether there is a file on disk to point
        # a file:// URL at, which is half of section 2.
        r("package           %s" % os.path.dirname(__file__))

        back = V.backend()
        if back is not None:
            # ToolSpec.version already carries the tool's name ("mutool
            # 1.23.10"), so do not print it twice.
            versions = ", ".join(spec.version
                                 for _, spec in sorted(back.tools.items()))
            r("backend           %s (%s)" % (back.name, back.mode))
            r("tools             %s" % versions)
            r("argv prefix       %s" % " ".join(list(back.tools.values())[0].argv))
            r("outline / invert  %s / %s" % (_yn(back.supports_outline),
                                             _yn(back.supports_invert)))
            r("cost per page     %.1fx MuPDF" % back.speed_factor)
            self.backend_label = "%s/%s %s" % (
                back.name, back.mode,
                ",".join(sorted(t.version for t in back.tools.values())))
            r.verdict("renderer", PASS, "")
        else:
            self.backend_label = "none"
            r("backend           NONE FOUND")
            for line in (V.backend_error() or "").splitlines():
                r("  " + line)
            r.verdict("renderer", FAIL, "no PDF renderer on this machine")
        nxt()

    # -- 2 ----------------------------------------------------------------

    def step_schemes(self, nxt):
        """Which <img src> schemes minihtml loads.

        data: is the one the package needs. file:// and res:// were measured
        dead on Windows/4200; if they live somewhere else we can stop
        inlining megabytes of base64 there, so they are worth the probes.
        """
        self.r.h("2. Which <img src> schemes load")
        # Kept narrower than any plausible viewport: an image wider than the
        # view would confound "did not load" with "was scaled down to fit".
        png = _stripes(240, PROBE_H)
        candidates = [("data: base64", "data", encode_png(png), PROBE_H)]
        try:
            path = _write_probe(png)
            candidates.append(("file:/// absolute", "file", _file_url(path), PROBE_H))
            candidates.append(("urllib pathname2url", "pathname2url",
                               _pathname2url(path), PROBE_H))
        except Exception as e:
            self.r("could not write a probe file: %s" % e)
        res_path, res_h = _resource_png()
        if res_path:
            candidates.append(("res:// package resource", "res",
                               "res://" + res_path, res_h))

        loaded = {}

        def got_chrome(dw, dh):
            self.empty_chrome = dh
            self.r("empty phantom baseline   +%.2f layout units" % dh)
            self.r("")
            self._probe(candidates, 0, loaded, done)

        def done():
            self.r("")
            if res_path:
                self.r("res:// probe used %s (%d px tall)" % (res_path, res_h))
            for kind, maker in (("data", lambda b: encode_png(b)),
                                ("file", lambda b: _file_url(_write_probe(b))),
                                ("pathname2url",
                                 lambda b: _pathname2url(_write_probe(b)))):
                if loaded.get(kind):
                    self.make_url = maker
                    self.scheme_used = kind
                    break
            # The other schemes are not a pass/fail: base64 working is the
            # requirement, they would only be an optimisation. But "did not
            # load" and "was never probed" are different answers, so say which.
            probed = set(kind for _, kind, _, _ in candidates)
            others = [n for n in ("file", "pathname2url", "res") if loaded.get(n)]
            missing = [n for n in ("file", "res") if n not in probed]
            self.other_schemes = ",".join(others) if others else "none"
            if others:
                self.r("Note: %s also load(s) here, so PdfPane could skip "
                       "base64 on this platform." % ", ".join(others))
            else:
                self.r("Note: no scheme other than data: loads%s -- inlining "
                       "base64 is mandatory here, as it is on Windows/4200."
                       % ("" if not missing else
                          " (not probed: %s)" % ", ".join(missing)))

            if loaded.get("data"):
                self.r.verdict("data: URLs load", PASS,
                               "the whole design rests on this")
            elif self.make_url:
                self.r.verdict("data: URLs load", FAIL,
                               "but %s does -- PdfPane could be ported to it here"
                               % self.scheme_used)
            else:
                self.r.verdict("data: URLs load", FAIL,
                               "no scheme loads; PdfPane cannot show a page on "
                               "this build")
            nxt()

        self.bench.measure("<span>x</span>", got_chrome)

    def _probe(self, candidates, i, loaded, done):
        if i >= len(candidates):
            done()
            return
        name, kind, src, height = candidates[i]

        def got(dw, dh):
            ok = dh > self.empty_chrome + height * 0.5
            loaded[kind] = ok
            shown = src if len(src) <= 58 else src[:52] + "...(%d chars)" % len(src)
            self.r("%-24s +%7.2f  %-10s %s"
                   % (name, dh, "LOADED" if ok else "not loaded", shown))
            self._probe(candidates, i + 1, loaded, done)

        self.bench.measure('<img src="%s">' % src, got)

    # -- 3 ----------------------------------------------------------------

    def step_scale(self, nxt):
        """Image pixels -> layout units, by slope so chrome cancels out."""
        self.r.h("3. Image pixels to layout units")
        if not self.make_url:
            self.r("no <img src> scheme loads here, so there is nothing to scale.")
            self.r.verdict("1:1 pixel mapping", UNKNOWN, "no image ever loaded")
            nxt()
            return
        h1, h2 = 200, 600
        src1 = self.make_url(_stripes(240, h1))
        src2 = self.make_url(_stripes(240, h2))

        def got_small(dw, d1):
            def got_large(dw2, d2):
                self.slope = (d2 - d1) / float(h2 - h1)
                self.chrome = d1 - h1 * self.slope
                self.r("%dpx image  +%.2f layout units" % (h1, d1))
                self.r("%dpx image  +%.2f layout units" % (h2, d2))
                self.r("slope              %.4f layout units per image px"
                       % self.slope)
                self.r("phantom chrome     %.2f layout units (line_height %.1f + "
                       "phantom padding)" % (self.chrome, self.view.line_height()))
                if self.slope <= 0:
                    self.r.verdict("1:1 pixel mapping", UNKNOWN,
                                   "the phantom gained no height with the image")
                elif abs(self.slope - 1.0) < 0.01:
                    self.r.verdict("1:1 pixel mapping", PASS,
                                   "rasterise to viewport_extent()[0] exactly")
                else:
                    self.r.verdict("1:1 pixel mapping", FAIL,
                                   "rasterise to viewport_extent()[0] * %.3f here, "
                                   "or the page is blurry" % (1.0 / self.slope))
                nxt()

            self.bench.measure('<img src="%s">' % src2, got_large)

        self.bench.measure('<img src="%s">' % src1, got_small)

    # -- 4 ----------------------------------------------------------------

    def step_reserve(self, nxt):
        """Does width+height reserve a box for an image that cannot decode?

        Non-resident pages are 1x1 placeholders stretched to the page box. If
        the box is not reserved, the document height changes as pages stream
        in and the scrollbar jumps on every scroll.

        Measured as a two-point slope over two declared heights of the *same*
        dead image, exactly as section 3 does over two real ones: the phantom
        chrome and the broken-image line box are identical in both, so they
        cancel and no pixel scale is needed. That matters on a platform where
        no image loads at all -- section 3 cannot produce a scale there, and
        that is precisely where we most want to know whether placeholders
        still hold their height.

        Do not difference against the same image with the height dropped.
        That phantom is not zero-height: a dead image still occupies a broken
        -image line box (~one line_height), so the difference reads a whole
        line short -- 382 units for a declared 400 on ST 4200 -- and reports
        a working platform as broken.
        """
        self.r.h("4. Box reservation for an undecodable image")
        h1, h2 = 400, 800

        def got_small(dw, d1):
            def got_large(dw2, d2):
                def got_width_only(dw3, d3):
                    slope = (d2 - d1) / float(h2 - h1)
                    self.r('width=240 height=%d  +%.2f layout units' % (h1, d1))
                    self.r('width=240 height=%d  +%.2f layout units' % (h2, d2))
                    self.r('slope                 %.4f layout units per '
                           'declared px' % slope)
                    self.r('width=240 (no height) +%.2f layout units -- a dead '
                           'image still holds a line box, so this is NOT the '
                           'baseline to subtract' % d3)
                    px = self._to_px(d1)
                    if px is not None:
                        self.r('via the measured scale: %.0f px reserved for a '
                               'declared %d' % (px, h1))
                    expected = self.slope if self.slope > 0 else 1.0
                    if abs(slope - expected) <= 0.02:
                        self.r.verdict("declared box is reserved", PASS,
                                       "placeholders hold the document height "
                                       "constant%s" % ("" if self.slope > 0 else
                                                       " (assuming 1 unit = 1 "
                                                       "px; the scale is "
                                                       "unmeasurable with no "
                                                       "image loading)"))
                    elif abs(slope) < 0.02:
                        self.r.verdict("declared box is reserved", FAIL,
                                       "height is ignored for a dead image, so "
                                       "the scrollbar will jump as pages load")
                    else:
                        self.r.verdict("declared box is reserved", FAIL,
                                       "declared px are reserved at %.4f units "
                                       "each, not %.4f -- placeholders will not "
                                       "hold the page box" % (slope, expected))
                    nxt()

                self.bench.measure('<img src="%s" width="240">' % _GARBAGE,
                                   got_width_only)

            self.bench.measure('<img src="%s" width="240" height="%d">'
                               % (_GARBAGE, h2), got_large)

        self.bench.measure('<img src="%s" width="240" height="%d">'
                           % (_GARBAGE, h1), got_small)

    # -- 5 ----------------------------------------------------------------

    def step_drift(self, nxt):
        """Re-rendering a visible page must not move the viewport."""
        self.r.h("5. PhantomSet.update() scroll drift")
        self.bench.clear()
        if not self.make_url:
            self.r("no image loads, so a phantom has no height to scroll past.")
            self.r.verdict("update() preserves scroll", UNKNOWN, "no image loaded")
            nxt()
            return

        view = self.view
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_pages")
        srcs = [self.make_url(_stripes(240, 220)),
                self.make_url(_stripes(244, 220))]     # same height, new bytes
        n = 24

        def build(changed):
            out = []
            for i in range(n):
                point = view.text_point(i, 0)
                src = srcs[1] if i in changed else srcs[0]
                out.append(sublime.Phantom(
                    sublime.Region(point, point),
                    '<body id="pdfpane" style="margin:0; padding:0;">'
                    '<img src="%s"></body>' % src,
                    sublime.LAYOUT_BLOCK))
            return out

        ps.update(build(()))

        def scrolled():
            view.show_at_center(view.text_point(12, 0))
            sublime.set_timeout(before, SETTLE_MS)

        def before():
            self.drift_from = view.viewport_position()[1]
            ps.update(build({12}))          # same size, freshly "rendered"
            sublime.set_timeout(after, SETTLE_MS)

        def after():
            drift = view.viewport_position()[1] - self.drift_from
            self.r("viewport y before update  %.1f" % self.drift_from)
            self.r("viewport y after update   %.1f"
                   % view.viewport_position()[1])
            self.r("drift                     %.1f layout units" % drift)
            ps.update([])
            self.drift = drift
            if self.drift_from < 1.0:
                self.r.verdict("update() preserves scroll", UNKNOWN,
                               "the view never scrolled, so nothing was tested")
            elif abs(drift) < 1.0:
                self.r.verdict("update() preserves scroll", PASS,
                               "pages can stream in under the reader")
            else:
                self.r.verdict("update() preserves scroll", FAIL,
                               "the viewer must save and restore "
                               "viewport_position() around every update")
            nxt()

        sublime.set_timeout(scrolled, SETTLE_MS)

    # -- 6 ----------------------------------------------------------------

    def step_horizontal(self, nxt):
        """Never measured before: does an over-wide phantom widen the layout?

        Every earlier measurement read layout_extent()[1]. If [0] does not
        grow, an image wider than the viewport is clipped and there is no
        horizontal scrollbar to pan with -- which caps zoom at fit-width.
        """
        self.r.h("6. Horizontal axis (gates zoom beyond fit-width)")
        view = self.view
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_wide")
        wide = max(400, int(self.vw * 2))
        point = view.text_point(0, 0)
        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<img src="%s" width="%d" height="60"></body>' % (_SWATCH, wide),
            sublime.LAYOUT_BLOCK)])

        def measured():
            self.wide_w = view.layout_extent()[0]
            self.h_grew = self.wide_w > self.base_w + 1.0
            # A wider layout is only useful if the viewport can actually be
            # moved along it; set_viewport_position hard-codes x to 0
            # everywhere in the viewer today, so this is the check that
            # matters for panning.
            target = max(0.0, self.wide_w - self.vw) / 2.0
            view.set_viewport_position((target, 0.0), False)
            self.pan_target = target
            sublime.set_timeout(panned, SETTLE_MS)

        def panned():
            got = view.viewport_position()[0]
            self.r("declared image width      %d px" % wide)
            self.r("layout_extent()[0]        %.1f -> %.1f (viewport %.1f)"
                   % (self.base_w, self.wide_w, self.vw))
            self.r("requested viewport x      %.1f" % self.pan_target)
            self.r("actual viewport x         %.1f" % got)
            view.set_viewport_position((0.0, 0.0), False)
            ps.update([])
            if self.h_grew and got > 1.0:
                self.r.verdict("horizontal scrolling", PASS,
                               "zoom past fit-width is usable; the viewer must "
                               "stop hard-coding viewport x to 0")
            elif self.h_grew:
                self.r.verdict("horizontal scrolling", FAIL,
                               "the layout widens but the viewport will not pan")
            else:
                self.r.verdict("horizontal scrolling", FAIL,
                               "an over-wide page is clipped; keep zoom at or "
                               "below fit-width")
            nxt()

        sublime.set_timeout(measured, SETTLE_MS)

    # -- 7 ----------------------------------------------------------------

    def step_center(self, nxt):
        """Does text-align:center do anything to a LAYOUT_BLOCK phantom?

        It only can if the phantom body's containing block is wider than the
        image. If LAYOUT_BLOCK shrink-wraps to its content the property is a
        no-op and centering has to be done with padding computed in Python.
        The proxy is layout_extent()[0]: a body that stretches to the viewport
        widens the layout, a body that shrink-wraps does not.
        """
        self.r.h("7. Centering a narrow page")
        narrow = 200

        def got_plain(dw_plain, dh):
            def got_centered(dw_centered, dh2):
                plain_w = self.base_w + dw_plain
                centered_w = self.base_w + dw_centered
                self.r("buffer only               %.1f" % self.base_w)
                self.r("%dpx image, plain         %.1f" % (narrow, plain_w))
                self.r("%dpx image, centered      %.1f" % (narrow, centered_w))
                self.r("viewport width            %.1f" % self.vw)
                if self.h_grew is False:
                    self.r.verdict("text-align:center works", UNKNOWN,
                                   "phantom width does not reach "
                                   "layout_extent()[0] here (section 6), so "
                                   "this proxy cannot see it")
                elif centered_w > plain_w + 4.0 and centered_w >= self.vw * 0.95:
                    self.r.verdict("text-align:center works", PASS,
                                   "the phantom body spans the viewport, so the "
                                   "image can be centred in it")
                elif abs(centered_w - plain_w) <= 1.0:
                    self.r.verdict("text-align:center works", FAIL,
                                   "LAYOUT_BLOCK shrink-wraps to the image; "
                                   "centre with a computed padding-left instead")
                else:
                    self.r.verdict("text-align:center works", UNKNOWN,
                                   "the widths moved but not to the viewport "
                                   "edge; read the numbers above")
                nxt()

            self.bench.measure(
                '<div style="text-align:center;">'
                '<img src="%s" width="%d" height="60"></div>' % (_SWATCH, narrow),
                got_centered)

        self.bench.measure('<img src="%s" width="%d" height="60">'
                           % (_SWATCH, narrow), got_plain)

    # -- 8 ----------------------------------------------------------------

    def step_overlay(self, nxt):
        """Can a second image sit on top of the page without adding height?

        The README calls on-page search highlighting impossible because
        minihtml has no absolute positioning. It does have position:relative
        with negative offsets -- but relative positioning normally *keeps* the
        element's space in flow, so the question is whether the phantom grows
        by the page height or by the sum. A negative margin-bottom is the
        second candidate for cancelling the reserved space.

        **Height alone cannot answer this.** Images are inline by default, so
        two adjacent <img> tags lay out side by side and the phantom is as
        tall as the taller one -- identical to the number a working overlay
        produces. The first version of this check compared heights only, saw
        300 == 300 and declared success; the visual check showed the two
        rectangles sitting next to each other. Width is what separates
        stacking from adjacency, so every case asserts both, and the band is
        display:block to put it beneath the page in the first place.
        """
        self.r.h("8. Translucent overlay (gates on-page search highlighting)")
        if not self.make_url:
            self.r.verdict("overlay is free of layout height", UNKNOWN,
                           "no <img> scheme loads here")
            nxt()
            return

        page_h, band_h = 300, 60
        natural = self.make_url(_stripes(240, page_h))
        page = '<img src="%s" width="240" height="%d">' % (_SWATCH, page_h)

        def measure_all(cases, done):
            """(label, html) pairs in order -> done([(label, dw, dh)])."""
            out = []

            def run(i):
                if i == len(cases):
                    return done(out)

                def got(dw, dh):
                    out.append((cases[i][0], dw, dh))
                    run(i + 1)

                self.bench.measure(cases[i][1], got)

            run(0)

        # -- does the construct still paint? -------------------------------
        # A declared width/height reserves the box whether or not the image
        # decodes (section 4), so a construct that suppresses drawing is
        # invisible to any measurement that declares one. Drop the
        # attributes and the two cases separate cleanly: a picture that is
        # drawn contributes its own height, one that is dropped contributes
        # a broken-image line box.
        paint = [("bare <img>               ", '<img src="%s">' % natural),
                 ("<img style=display:block>",
                  '<img src="%s" style="display:block;">' % natural),
                 ("<img> inside a <div>     ",
                  '<div><img src="%s"></div>' % natural)]

        def after_paint(results):
            self.r("Does the construct still paint? Measured with no declared")
            self.r("width/height, so a drawn image contributes its own %d px"
                   % page_h)
            self.r("and a dropped one contributes only a line box.")
            self.r("")
            painted = {}
            for label, _dw, dh in results:
                ok = dh > page_h * 0.5
                painted[label.strip()] = ok
                self.r("%s  %+.2f tall   %s"
                       % (label, dh, "painted" if ok else "NOT PAINTED"))
            self.r("")

            block_ok = painted.get("<img style=display:block>", False)
            div_ok = painted.get("<img> inside a <div>", False)
            if not block_ok:
                self.r("display:block on an <img> reserves its box but draws")
                self.r("nothing here, so it cannot carry a highlight band.")
                self.r("")

            # Images are inline, so two adjacent ones sit side by side rather
            # than stacking. Block <div> rows put the band beneath the page
            # without styling the <img> itself; position:relative lifts it
            # back over the page and a negative margin gives back the space.
            rel = "position:relative; top:-%dpx;" % band_h
            rel_m = rel + " margin-bottom:-%dpx;" % band_h
            band = '<img src="%s" width="240" height="%d">' % (_HIGHLIGHT,
                                                               band_h)
            cases = [("inline, top only       ", "inline",
                      page + '<img src="%s" width="240" height="%d" '
                             'style="%s">' % (_HIGHLIGHT, band_h, rel), False)]
            if div_ok:
                cases += [
                    ("<div> rows, top only   ", "div",
                     '<div>%s</div><div style="%s">%s</div>'
                     % (page, rel, band), True),
                    ("<div> rows, top+-margin", "div",
                     '<div>%s</div><div style="%s">%s</div>'
                     % (page, rel_m, band), True)]
            if block_ok:
                cases += [
                    ("display:block, top+-margin", "inline",
                     page + '<img src="%s" width="240" height="%d" '
                            'style="display:block; %s">'
                            % (_HIGHLIGHT, band_h, rel_m), True)]

            bases = [("inline", page), ("div", '<div>%s</div>' % page)]

            def after_bases(base_results):
                base = {label: (dw, dh) for label, dw, dh in base_results}

                def after_cases(case_results):
                    found = []
                    for (label, family, _html, stacks), (_l, dw, dh) in zip(
                            cases, case_results):
                        base_w, base_h = base[family]
                        same_w = abs(dw - base_w) < 2.0
                        same_h = abs(dh - base_h) < 2.0
                        note = ""
                        if not same_w:
                            note = "   <- beside, not on top"
                        elif not same_h:
                            note = "   <- keeps its own space in flow"
                        self.r("%s  %+.2f wide  %+.2f tall%s"
                               % (label, dw, dh, note))
                        if same_w and same_h and stacks:
                            found.append(label.strip())
                    if found:
                        self.r.verdict(
                            "overlay is free of layout height", PASS,
                            "%s costs no width and no height -- but only the "
                            "visual check below can show whether the band is "
                            "drawn OVER the page; no measurement sees z-order"
                            % found[0])
                    else:
                        self.r.verdict(
                            "overlay is free of layout height", FAIL,
                            "nothing stacks without cost; the README's "
                            "'impossible' claim stands and highlighting stays "
                            "out of scope")
                    nxt()

                self.r("")
                for label, (dw, dh) in sorted(base.items()):
                    self.r("page alone (%-6s)      %+.2f wide  %+.2f tall"
                           % (label, dw, dh))
                measure_all([(c[0], c[2]) for c in cases], after_cases)

            measure_all(bases, after_bases)

        measure_all(paint, after_paint)

    # -- 9 ----------------------------------------------------------------

    def step_scaling(self, nxt):
        """What a large phantom set actually costs.

        The 0.2 ms/page in the notes is an empty->8 measurement multiplied by
        1000, which assumes update() is linear and free of per-set overhead.
        Time the three phases separately -- html construction, Phantom
        construction, ps.update() -- because only the first is ours to
        optimise, and add the settle, since update() returns before Sublime
        has laid anything out.

        The steady-state case is the one the viewer lives in: N phantoms
        already resident, 8 of them replaced by freshly rendered pages.
        """
        self.r.h("9. Phantom cost at scale")
        view = self.view
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_scale")
        width = max(200, int(self.vw) - 28)
        height = int(width * 792.0 / 612.0)     # a letter page at fit-width
        self.r("placeholders %dx%d px, one per buffer line" % (width, height))
        self.r("(Placeholders, not rendered pages: a resident page carries a")
        self.r("few hundred KB of base64 but only the window of them does, so")
        self.r("this is the cost the viewer pays for the whole document.)")
        self.r("settle ms is time to a stable layout_extent(); * means it hit")
        self.r("the watchdog rather than settling.")
        self.r("")
        self.r("%-7s %10s %10s %10s %10s" %
               ("N", "html ms", "Phantom ms", "update ms", "settle ms"))
        self.scale_rows = []

        def page_html(src):
            return ('<body id="pdfpane" style="margin:0; padding:0;">'
                    '<img src="%s" width="%d" height="%d"></body>'
                    % (src, width, height))

        def build(n, changed=()):
            t0 = time.perf_counter()
            htmls = [page_html(_SWATCH_ALT if i in changed else _SWATCH)
                     for i in range(n)]
            t1 = time.perf_counter()
            phantoms = []
            for i in range(n):
                point = view.text_point(i, 0)
                phantoms.append(sublime.Phantom(sublime.Region(point, point),
                                                htmls[i], sublime.LAYOUT_BLOCK))
            t2 = time.perf_counter()
            ps.update(phantoms)
            t3 = time.perf_counter()
            return ((t1 - t0) * 1000.0, (t2 - t1) * 1000.0, (t3 - t2) * 1000.0)

        def cold(i):
            if i >= len(SCALE_SIZES):
                ps.update([])
                _watch_settle(view, lambda ms, late: steady())
                return
            n = SCALE_SIZES[i]
            t_html, t_ph, t_up = build(n)

            def settled(ms, late):
                self.r("%-7d %10.1f %10.1f %10.1f %9.1f%s"
                       % (n, t_html, t_ph, t_up, ms, "*" if late else " "))
                self.scale_rows.append((n, t_html, t_ph, t_up, ms))
                # Each N is an empty->N measurement, so the clear has to have
                # settled before the next one starts.
                ps.update([])
                _watch_settle(view, lambda ms2, late2: cold(i + 1))

            _watch_settle(view, settled)

        def steady():
            n = SCALE_SIZES[-1]
            build(n)                            # get N resident first
            _watch_settle(view, lambda ms, late: then())

            def then():
                changed = set(range(400, 408))
                t_html, t_ph, t_up = build(n, changed)

                def settled(ms, late):
                    self.r("")
                    self.r("%d -> %d with 8 pages replaced (the steady state):"
                           % (n, n))
                    self.r("%-7s %10.1f %10.1f %10.1f %9.1f%s"
                           % ("8/%d" % n, t_html, t_ph, t_up, ms,
                              "*" if late else " "))
                    self.steady_ms = t_html + t_ph + t_up
                    ps.update([])
                    report()

                _watch_settle(view, settled)

        def report():
            self.r("")
            if not self.scale_rows:
                self.r.verdict("phantom cost at scale", UNKNOWN, "nothing timed")
                nxt()
                return
            n, t_html, t_ph, t_up, ms = self.scale_rows[-1]
            total = t_html + t_ph + t_up
            self.r("%d phantoms cost %.1f ms of blocked UI thread (%.3f ms/page) "
                   "plus %.0f ms of layout." % (n, total, total / n, ms))
            if hasattr(self, "steady_ms"):
                self.r("The steady-state rebuild -- the one that happens on "
                       "every scroll tick -- costs %.1f ms." % self.steady_ms)
            self.big_total = total
            # The number that matters is the steady-state one, because the
            # viewer pays it on every poll tick, on the UI thread, while the
            # user is scrolling. Three frames of block is a felt hitch.
            cost = getattr(self, "steady_ms", total)
            if cost < 50.0:
                self.r.verdict("phantom cost at scale", PASS,
                               "%.1f ms to rebuild %d phantoms -- cheap enough "
                               "to do on every tick" % (cost, n))
            else:
                self.r.verdict("phantom cost at scale", FAIL,
                               "%.0f ms to rebuild %d phantoms blocks the UI "
                               "thread; rebuild only when the resident set "
                               "changes, or keep phantoms per-page" % (cost, n))
            nxt()

        cold(0)

    # -- 10 ---------------------------------------------------------------

    def step_hotspots(self, nxt):
        """What a page tiled with overlays costs, and whether a click lands.

        Section 9 measured whole phantoms. Hotspots are elements *inside*
        one, which is a different shape of cost: the html string grows and
        minihtml's parse and layout grow with it, while the phantom count
        stays at one per page. The counts bracket the real uses -- a handful
        for search hits, one per text line for precise inverse search, one
        per word for click-to-select.

        Clickability cannot be measured at all. sublime.Phantom takes an
        on_navigate callback, but nothing here can synthesise the click, so
        the verdict stays UNKNOWN and an interactive probe is left under the
        report for a human to press.
        """
        self.r.h("10. Overlay density and clickability")
        view = self.view
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_hot")
        page_w, page_h, band_h = 240, 600, 12
        page = ('<div><img src="%s" width="%d" height="%d"></div>'
                % (_SWATCH, page_w, page_h))

        def rows(n, tight):
            """n bands spread down the page, each free of layout height.

            An inline <img> sits on the text baseline, so its row keeps a few
            units of descender space that the negative margin does not cancel.
            One row's worth is invisible; a thousand rows' worth is a page
            that grows as it gains hotspots. `tight` collapses the line box,
            and the free column says whether it was needed.
            """
            style = "position:relative;"
            if tight:
                style += " line-height:0; font-size:0;"
            out = []
            for i in range(n):
                y = int((i + 1) * page_h / float(n + 1))
                out.append('<div style="%s top:-%dpx; margin-bottom:-%dpx;">'
                           '<img src="%s" width="%d" height="%d"></div>'
                           % (style, page_h - y, band_h, _HIGHLIGHT, page_w,
                              band_h))
            return "".join(out)

        def build(n, tight):
            t0 = time.perf_counter()
            html = ('<body id="pdfpane" style="margin:0; padding:0;">%s%s'
                    '</body>' % (page, rows(n, tight)))
            t1 = time.perf_counter()
            point = view.text_point(0, 0)
            phantom = sublime.Phantom(sublime.Region(point, point), html,
                                      sublime.LAYOUT_BLOCK)
            t2 = time.perf_counter()
            ps.update([phantom])
            t3 = time.perf_counter()
            return (len(html), (t1 - t0) * 1000.0, (t2 - t1) * 1000.0,
                    (t3 - t2) * 1000.0)

        self.r("One page phantom carrying N translucent bands, each a <div>")
        self.r("row pulled back over the page. N brackets the real uses: a")
        self.r("few for search hits, ~%d for one per text line, ~%d for one"
               % (HOTSPOT_SIZES[2], HOTSPOT_SIZES[-1]))
        self.r("per word. 'free' means the bands still cost no layout height.")
        self.r("")
        self.r("%-7s %9s %9s %11s %10s %10s %6s"
               % ("N", "html KB", "html ms", "Phantom ms", "update ms",
                  "settle ms", "free"))
        rows_out = []
        plan = ([(n, False) for n in HOTSPOT_SIZES] +
                [(HOTSPOT_SIZES[-1], True)])

        def one(i):
            if i >= len(plan):
                ps.update([])
                return report()
            n, tight = plan[i]
            size, t_html, t_ph, t_up = build(n, tight)

            def settled(ms, late):
                tall = view.layout_extent()[1]
                # rows_out[0] is the N=0 page, the height every other row is
                # free or not free relative to.
                free = (not rows_out) or abs(tall - rows_out[0][3]) < 2.0
                label = "%d%s" % (n, " tight" if tight else "")
                self.r("%-7s %9.1f %9.1f %11.1f %10.1f %9.1f%s %6s"
                       % (label, size / 1024.0, t_html, t_ph, t_up, ms,
                          "*" if late else " ", "yes" if free else "NO"))
                rows_out.append((n, t_html + t_ph + t_up, free, tall, tight))
                ps.update([])
                _watch_settle(view, lambda ms2, late2: one(i + 1))

            _watch_settle(view, settled)

        def report():
            self.r("")
            if not rows_out:
                self.r.verdict("overlay density", UNKNOWN, "nothing timed")
                return click_probe()
            # One page is rebuilt per scroll tick at most; the budget is one
            # 60 Hz frame for the whole resident window, so divide by it.
            resident = 8
            budget = 16.0 / resident
            # Cost and freeness are independent failures with different
            # fixes, and collapsing them into one list produced a FAIL that
            # blamed the frame budget while the table above it read 1.5 ms.
            # n > 0 matters too: "0 hotspots fit the budget" is not a pass.
            def usable(rows):
                return [n for n, cost, free, _tall, _g in rows
                        if n and free and cost <= budget]

            plain = [row for row in rows_out if not row[4]]
            tights = [row for row in rows_out if row[4]]
            plain_ok = usable(plain)
            tight_ok = usable(tights)
            over = [(n, cost) for n, cost, free, _t, _g in rows_out
                    if n and free and cost > budget]
            worst = plain[-1]
            self.r("At %d resident pages and a 16 ms frame, each page has "
                   "%.1f ms." % (resident, budget))
            self.r("%d bands on one page cost %.1f ms and the page is %s."
                   % (worst[0], worst[1],
                      "still free of layout height" if worst[2]
                      else "NO LONGER free of layout height"))
            if tights and not worst[2]:
                self.r("With line-height:0 the same %d bands are %s -- so the "
                       "descender space under an inline <img> is what grows "
                       "the page, and collapsing the line box is the fix."
                       % (tights[-1][0],
                          "free again" if tights[-1][2] else "still not free"))

            best = max(plain_ok) if plain_ok else 0
            how = ""
            if not plain_ok and tight_ok:
                best = max(tight_ok)
                how = ", with line-height:0 on the row (plain rows keep the "
                how += "descender space and grow the page)"
            if best >= HOTSPOT_SIZES[2]:
                self.r.verdict("overlay density", PASS,
                               "%d bands per page inside the frame budget%s -- "
                               "enough for one hotspot per word" % (best, how))
            elif best:
                self.r.verdict("overlay density", PASS,
                               "only %d bands per page fit%s: search "
                               "highlighting yes, one hotspot per word no"
                               % (best, how))
            elif over:
                self.r.verdict("overlay density", FAIL,
                               "%d bands cost %.1f ms against a %.1f ms "
                               "budget; build overlays off the tick"
                               % (over[0][0], over[0][1], budget))
            else:
                self.r.verdict("overlay density", FAIL,
                               "bands never stop costing layout height, in "
                               "any configuration; they cannot be layered "
                               "over a page")
            click_probe()

        def click_probe():
            self.r("")
            self.r("Clickability cannot be measured -- nothing here can press "
                   "a link. A probe is left under the visual check below; "
                   "press it and add the result to the report.")
            self.r.verdict("overlay click is delivered", UNKNOWN,
                           "needs a human; press the marked box below the "
                           "report")
            nxt()

        one(0)

    # -- 11 ---------------------------------------------------------------

    def step_bandx(self, nxt):
        """Can a band be placed at an x offset, and does wrapping cost height?

        Everything proven so far is a full-width band at x=0, which is enough
        for nothing real: a search highlight sits around one word, and
        centering a narrow page needs the page itself moved right. Neither
        has been painted here.

        The second question is the wrapper. Today a page is a bare inline
        <img> in the body; the proven overlay construct wraps it in a <div>.
        If those two differ in height by even one unit, a page gains height
        the moment it gains its first highlight, every later page's offset in
        layout.py is wrong for exactly the pages being read, and calibrate()
        smears the error across the document.
        """
        self.r.h("11. Horizontal placement and the <div> wrapper")
        page_w, page_h, band_h = 240, 200, 20
        band_w, offset = 60, 90
        page_img = '<img src="%s" width="%d" height="%d">' % (_SWATCH, page_w,
                                                              page_h)
        band_img = '<img src="%s" width="%d" height="%d">' % (_HIGHLIGHT,
                                                              band_w, band_h)
        clear_img = '<img src="%s" width="%d" height="%d">' % (
            _translucent((0, 0, 0, 0)), offset, band_h)
        row = ("line-height:0; font-size:0; position:relative; "
               "top:-%dpx; margin-bottom:-%dpx;" % (page_h, band_h))

        def measure_all(cases, done):
            out = []

            def run(i):
                if i == len(cases):
                    return done(out)

                def got(dw, dh):
                    out.append((cases[i][0], dw, dh))
                    run(i + 1)

                self.bench.measure(cases[i][1], got)

            run(0)

        # The wrapper question first: these two must be the same height, or
        # the overlay construct cannot be introduced per-page.
        wrapper = [("bare <img>          ", page_img),
                   ("<div> wrapped       ", "<div>%s</div>" % page_img)]

        def after_wrapper(results):
            (_l1, bare_w, bare_h), (_l2, div_w, div_h) = results
            self.r("%s  %+.2f wide  %+.2f tall" % (wrapper[0][0], bare_w,
                                                   bare_h))
            self.r("%s  %+.2f wide  %+.2f tall" % (wrapper[1][0], div_w,
                                                   div_h))
            same = abs(div_h - bare_h) < 0.5 and abs(div_w - bare_w) < 0.5
            self.r("wrapping the page in a <div> %s"
                   % ("costs nothing -- bands can be added to a page without "
                      "changing its height" if same else
                      "CHANGES THE BOX: emit the <div> form always, never "
                      "only when a page has bands"))
            self.r("")

            cases = [
                ("padding-left on row ",
                 "<div>%s</div><div style=\"%s padding-left:%dpx;\">%s</div>"
                 % (page_img, row, offset, band_img)),
                ("left: on row        ",
                 "<div>%s</div><div style=\"%s left:%dpx;\">%s</div>"
                 % (page_img, row, offset, band_img)),
                ("transparent spacer  ",
                 "<div>%s</div><div style=\"%s\">%s%s</div>"
                 % (page_img, row, clear_img, band_img)),
            ]

            def after_cases(results):
                free = []
                for label, dw, dh in results:
                    ok_w = abs(dw - div_w) < 2.0
                    ok_h = abs(dh - div_h) < 2.0
                    note = ""
                    if not ok_w:
                        note = "   <- widens the page"
                    elif not ok_h:
                        note = "   <- costs height"
                    self.r("%s  %+.2f wide  %+.2f tall%s"
                           % (label, dw, dh, note))
                    if ok_w and ok_h:
                        free.append(label.strip())
                self.r("")
                self.r("Free of cost is necessary and not sufficient: a band")
                self.r("drawn at x=0 measures exactly like one drawn at x=%d."
                       % offset)
                self.r("The picture below is what decides which technique")
                self.r("actually moves it.")
                if not free:
                    self.r.verdict("horizontal band placement", FAIL,
                                   "every technique costs width or height; a "
                                   "highlight cannot be positioned across the "
                                   "page")
                elif same:
                    self.r.verdict("horizontal band placement", PASS,
                                   "%s cost nothing -- check the ruler below "
                                   "for which one moved" % ", ".join(free))
                else:
                    self.r.verdict("horizontal band placement", PASS,
                                   "%s cost nothing, but the <div> wrapper "
                                   "changes the page box -- see above"
                                   % ", ".join(free))
                self.bandx_free = free
                nxt()

            measure_all(cases, after_cases)

        measure_all(wrapper, after_wrapper)

    # -- helpers -----------------------------------------------------------

    def _to_px(self, layout_units):
        """Layout units back to image pixels, chrome removed."""
        if self.slope <= 0:
            return None
        return (layout_units - self.chrome) / self.slope

    def _px(self, layout_units):
        px = self._to_px(layout_units)
        return "" if px is None else "  (~%.0f image px)" % px

    # -- output ------------------------------------------------------------

    def finish(self):
        self.bench.clear()
        r = self.r
        summary = ["PdfPane self-check", "=================="]
        summary.append("")
        summary.append(self.one_liner())
        summary.append("")
        summary.append("Paste the line above into a GitHub issue; the whole "
                       "report if you can.")
        summary.append("")
        summary.append("Summary")
        summary.append("-------")
        for name, status, note in r.verdicts:
            summary.append("  %-8s %s" % (status, name))
        lines = summary + r.lines + self.visual_note()

        text = "\n".join(lines)
        print(text)
        if self.view.is_valid():
            self.view.close()

        view = self.window.new_file()
        view.set_name("PdfPane self-check")
        view.set_scratch(True)
        view.settings().set("word_wrap", True)
        view.settings().set("gutter", False)
        view.run_command("append", {"characters": text})
        self.show_visuals(view)
        self.show_band_probe(view)
        self.show_click_probe(view)
        self.show_stack_probe(view)
        self.show_order_probe(view)
        self.show_cursor_probe(view)
        self.show_panel_probe(view)
        self.show_event_probe(view)
        self.show_pointer_probe(view)
        sublime.status_message("PdfPane self-check: done")

    def one_liner(self):
        """One pasteable line: everything a triage reply would ask for."""
        short = {"renderer": "renderer",
                 "data: URLs load": "data",
                 "1:1 pixel mapping": "px1:1",
                 "declared box is reserved": "box",
                 "update() preserves scroll": "scroll",
                 "horizontal scrolling": "hscroll",
                 "text-align:center works": "center",
                 "overlay is free of layout height": "overlay",
                 "phantom cost at scale": "phantoms",
                 "overlay density": "density",
                 "overlay click is delivered": "click",
                 "horizontal band placement": "bandx"}
        parts = ["%s=%s" % (short.get(name, name), status)
                 for name, status, _ in self.r.verdicts]
        return ("PdfPane ST%s %s/%s py%d.%d | %s | %s | slope %.3f drift %s "
                "other-schemes %s | %d phantoms %s ms"
                % (sublime.version(), sublime.platform(),
                   sublime.arch(), sys.version_info[0], sys.version_info[1],
                   getattr(self, "backend_label", "?"), " ".join(parts),
                   self.slope,
                   ("%.1f" % self.drift) if hasattr(self, "drift") else "?",
                   getattr(self, "other_schemes", "?"),
                   SCALE_SIZES[-1],
                   ("%.0f" % self.big_total) if hasattr(self, "big_total")
                   else "?"))

    def visual_note(self):
        blank = ("A blank space below means the visual check itself failed. It "
                 "does NOT mean this platform cannot load data: URLs -- "
                 "sections 2 to 8 above already answered that, and their "
                 "verdicts are the ones to trust. Please report the blank "
                 "anyway.")
        if self.r.status_of("data: URLs load") != PASS:
            blank = ("A blank space below is consistent with section 2: no "
                     "<img> scheme loads here and PdfPane cannot work on this "
                     "platform. Please say so in the report.")
        on_page = _over(_BAND_RGBA, _PAGE_RGB)
        on_bg = _over(_BAND_RGBA, _hex_to_rgb(self.view.style().get(
            "background")))
        return ["",
                "Visual check",
                "------------",
                "Below this line there should be a blue rectangle and, below "
                "it at a distance, a striped card. Two things to look at, "
                "because no measurement can see either one:",
                "  1. the lower part of the blue rectangle -- what COLOUR is "
                "it? A translucent yellow band is drawn over it, so:",
                "       GREEN, about %s   the band is ON the page. Overlays "
                "work here and on-page search highlighting is possible."
                % on_page,
                "       OLIVE, about %s   the band landed on the editor "
                "background instead, beside or below the page. It is not an "
                "overlay, whatever section 8 says." % on_bg,
                "     Colour is the test, not position: only compositing over "
                "blue can turn yellow green.",
                "  2. the striped card -- crisp black-and-white lines, or grey "
                "mush? Mush means the platform resamples phantom images and "
                "pages will render soft.",
                "Then two things to press: the green band of the click probe "
                "(section 10), and the OVERLAP of the two bands in the "
                "stacking probe (section 12). The second one decides whether "
                "a SyncTeX line hotspot may be drawn over a link, which the "
                "viewer currently refuses to assume.",
                blank,
                "",
                ""]

    def show_visuals(self, view):
        """The two questions layout_extent() cannot answer, drawn to be seen.

        Anchored at view.size() rather than a computed row: text_point()
        clamps to 0 when the buffer is not populated yet, which silently
        moves the whole check to the top of the report where nobody looks
        for it.

        Rows are <div>s and the <img> tags carry no display of their own:
        display:block on an <img> reserves the box but paints nothing here,
        which is how this picture came back blank once already.
        """
        page = '<div><img src="%s" width="240" height="120"></div>' % _SWATCH
        band = ('<div style="position:relative; top:-40px; '
                'margin-bottom:-40px;">'
                '<img src="%s" width="240" height="40"></div>' % _HIGHLIGHT)
        stripes = '<div><img src="%s"></div>' % encode_png(_stripes(120, 60))
        point = view.size()
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_visual")
        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">%s%s%s</body>'
            % (page, band, stripes),
            sublime.LAYOUT_BLOCK)])
        _keep.append(ps)

    def show_band_probe(self, view):
        """Which horizontal technique actually moves a band -- by eye.

        Section 11 can prove a technique costs no width and no height, and
        that is all it can prove: a band painted at x=0 measures exactly like
        one painted at x=90. Only the picture separates them, so each
        technique gets a row and the answer is which stripes are covered.
        """
        page_w, band_h, band_w, offset = 240, 18, 60, 90
        point = view.size()
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_bandx")
        # A ruler of alternating 30 px blocks, so the eye can read an offset
        # off the picture instead of judging "about a third of the way".
        ruler = encode_png(_blocks(page_w, 26, 30, (63, 155, 216),
                                   (40, 100, 140)))
        band = '<img src="%s" width="%d" height="%d">' % (_HIGHLIGHT, band_w,
                                                          band_h)
        clear = '<img src="%s" width="%d" height="%d">' % (
            _translucent((0, 0, 0, 0)), offset, band_h)
        row = ("line-height:0; font-size:0; position:relative; "
               "top:-26px; margin-bottom:-%dpx;" % band_h)
        techniques = [
            ("padding-left", '<div style="%s padding-left:%dpx;">%s</div>'
                             % (row, offset, band)),
            ("left:", '<div style="%s left:%dpx;">%s</div>' % (row, offset,
                                                               band)),
            ("spacer img", '<div style="%s">%s%s</div>' % (row, clear, band)),
        ]
        parts = []
        for name, markup in techniques:
            parts.append('<div style="padding:2px 0 0 0;">%s</div>'
                         '<div><img src="%s" width="%d" height="26"></div>%s'
                         % (name, ruler, page_w, markup))
        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:6px;">Band placement (section 11): each '
            'ruler below is %d px wide in blocks of 30. A yellow band %d px '
            'wide should sit over blocks 4 and 5, starting %d px from the '
            'left. A technique that leaves it at the far left does not move '
            'a band, whatever the numbers said.</div>%s</body>'
            % (page_w, band_w, offset, "".join(parts)),
            sublime.LAYOUT_BLOCK)])
        _keep.append(ps)

    def show_click_probe(self, view):
        """The one question that needs a finger rather than a number.

        sublime.Phantom takes an on_navigate callback and minihtml gives <a>
        a hit region for text. Whether an <a> wrapped around a translucent
        overlay is also clickable decides whether hotspots are reachable at
        all -- link rectangles, per-line targets for precise inverse search,
        word-level click-to-select. Nothing in this file can synthesise the
        press, so it is left here for a human.
        """
        point = view.size()
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_click")
        page = '<div><img src="%s" width="240" height="80"></div>' % _SWATCH
        hot = ('<div style="position:relative; top:-80px; '
               'margin-bottom:-80px;">'
               '<a href="pdfpane:hit?page=7&amp;line=42">'
               '<img src="%s" width="240" height="80"></a></div>' % _HIGHLIGHT)

        want = "pdfpane:hit?page=7&line=42"

        def clicked(href):
            # Substring matching called a rewritten href "intact" once: the
            # payload survived but '?' arrived as '/'. Compare the whole
            # string, because what a hotspot may encode is exactly what a
            # link-target scheme has to be built out of.
            if href == want:
                msg = "CLICK DELIVERED, href exact: %s" % href
            else:
                msg = ("CLICK DELIVERED, href REWRITTEN: sent %s, received %s"
                       % (want, href))
            print("PdfPane self-check: " + msg)
            sublime.status_message("PdfPane self-check: " + msg)
            ps.update([sublime.Phantom(
                sublime.Region(point, point),
                '<body id="pdfpane" style="margin:0; padding:0;">'
                '<div style="padding:6px;">%s<br>Overlay hotspots work here. '
                'Please add this line to the report.</div></body>' % msg,
                sublime.LAYOUT_BLOCK)])

        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:6px;">Click probe (section 10): press the '
            'green area below -- it is a translucent band wrapped in an '
            '&lt;a&gt;, lying over a blue rectangle. If pressing it does '
            'nothing, an overlay cannot be a hotspot on this platform, and '
            'that is worth reporting too.</div>%s%s</body>' % (page, hot),
            sublime.LAYOUT_BLOCK, clicked)])
        _keep.append(ps)

    def show_event_probe(self, view):
        """Does a click on a phantom say WHERE it landed, and with what held?

        The question the whole annotation input design turns on. Two facts
        from `changelog.txt`, both at build 4107 and so inside our floor:

          - "Minihtml now processes subl: links, running them as commands";
          - "The event parameter passed to commands when a minihtml link is
            clicked changed from a two-element list to a dict with the keys
            x and y".

        If that event really arrives, a page needs ONE hotspot instead of a
        grid of several hundred word-sized ones -- 356 to 443 words on a
        dense page, about 114 KB of html each time -- and the click can be
        located to the pixel rather than to a cell. `Command.want_event()`
        is the opt-in: "receive an Event argument when the command is
        triggered by a mouse action ... determine which portion of the view
        was clicked on".

        And `modifier_keys` is the second question. The changelog adds it to
        the event dicts of the quick panel, of input handlers and of MENU
        invocations -- and says nothing about minihtml links, which is a
        reason to measure rather than to assume either way. If a held shift
        does come through, click-to-highlight-a-word and shift-click-to-take
        the whole line are one gesture apart. If it does not, the granularity
        has to come from somewhere else.

        The band is 240x80 with 20px vertical stripes on it -- _blocks draws
        columns, not squares, which the first version of this text called a
        grid of squares. The stripes are enough: they say which column a
        click landed in, and the two corner clicks give the scale.
        """
        point = view.size()
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_event")
        grid = encode_png(_blocks(240, 80, 20, (74, 84, 96), (96, 108, 122)))
        hot = ('<div style="line-height:0; font-size:0;">'
               '<a href="subl:pdf_pane_selfcheck_event">'
               '<img src="%s" width="240" height="80"></a></div>' % grid)
        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:6px;">Event probe (section 15): the grid '
            'below is one &lt;a&gt; whose href is a <b>subl:</b> link, not '
            'an on_navigate callback. Click it <b>three times</b> -- once '
            'plainly near the TOP-LEFT corner, once near the BOTTOM-RIGHT '
            'corner, and once with <b>shift</b> held. Each click prints a '
            'line to the console. Please paste all three.<br>'
            'The stripes are 20px wide and the band is 240x80. If nothing '
            'prints at all, subl: links do not run commands from a phantom, '
            'and that is the answer.'
            '</div>%s</body>' % hot,
            sublime.LAYOUT_BLOCK)])
        _keep.append(ps)

    ROW = ("line-height:0; font-size:0; position:relative; "
           "top:-%dpx; margin-bottom:-24px; padding-left:%dpx;")

    def show_pointer_probe(self, view):
        """What decides the mouse pointer over a phantom, and what it can say.

        Section 16, and it exists to retire a fact of ours that is wrong.
        `viewer.py:137` and `overlay.py:75` say "cursor is honoured on a bare
        <a> and ignored inside this construct". The first half is false:
        **`cursor` is not a minihtml property at all.** In the 7.4 MB
        sublime_text.exe of build 4200 the byte run appears exactly once, as
        part of the setting name `inverse_cursor_state`, with no reference
        from minihtml's CSS property chain, and no cursor VALUE keyword
        (pointer, hand, arrow, ibeam, crosshair) occurs anywhere. So the
        arrow seen in 2026-08-18 was not the declaration working.

        What the disassembly says instead: minihtml has one function that
        hit-tests a point, walks up for an <a>, and looks for an `href`. Its
        only two callers are the mouse handler and the cursor callback,
        whose whole body is "call it, and only if true ask for the hand".
        The non-link default writes the arrow. So **the hand and the click
        are the same fact**, and the hand over the whole page comes from one
        band of ours -- the full-page focus anchor -- rather than from a
        limit of the API.

        That is a claim about a binary, and a claim about a binary is worth
        exactly as much as its next contradiction. Everything below is the
        contradiction, made cheap.
        """
        point = view.size()
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_pointer")
        band = lambda w=360: ('<img src="%s" width="%d" height="24">'
                              % (_HIGHLIGHT, w))
        swatch = ('<div><img src="%s" width="420" height="220"></div>'
                  % _SWATCH)

        def row(inner, up, pad=20):
            return '<div style="%s">%s</div>' % (self.ROW % (up, pad), inner)

        # A: the predicate. An <a href>, an <a> WITHOUT href, and a bare
        #    <img> -- three bands that look identical and should not feel it.
        a = (swatch
             + row('<a href="pdfpane:cur/1">%s</a>' % band(), 200)
             + row('<a>%s</a>' % band(), 150)
             + row(band(), 100))

        # B: does the hand stop at the anchor's own width, or run the line?
        b = (swatch
             + row('<a href="pdfpane:cur/2">%s</a>' % band(40), 120, pad=0))

        # C: an unknown declaration. If it costs the element its href, our
        #    own rows are at risk -- they all carry style -- and it would
        #    retroactively explain the 2026-08-18 reading.
        c = ('<div><a href="pdfpane:cur/3">%s</a></div>' % band(200)
             + '<div><a href="pdfpane:cur/4" style="cursor: default;">%s</a>'
               '</div>' % band(200)
             + '<div><a href="pdfpane:cur/5" style="zzz: default;">%s</a>'
               '</div>' % band(200))

        # D: `title` is one of only seven attributes minihtml interns, and
        #    the disassembly says it reaches the real tooltip control after a
        #    ~618 ms dwell, splitting on newlines. A hover affordance that
        #    needs no anchor at all would be new.
        d = ('<div><a href="pdfpane:cur/6" title="Go to page 4">%s</a></div>'
             % band(200)
             + '<div><a href="pdfpane:cur/7">%s</a></div>' % band(200)
             + '<div><img src="%s" width="200" height="24" title="figure 3">'
               '</div>' % _HIGHLIGHT
             + '<div><a href="pdfpane:cur/8" title="line one&#10;line two">'
               '%s</a></div>' % band(200))

        # G: the SAME construct the pages actually draw -- overlay.band_row,
        #    negative top and all -- with the title in three places. D put
        #    it on the <a> and on a bare <img> and both raised a tooltip;
        #    the first thing built on that finding put it on an <img> INSIDE
        #    an <a>, and no tooltip appeared in a real tab. So the question
        #    is not whether `title` works but where it survives, and only
        #    the real construct can answer it.
        PAGE_H = 220
        faint = _translucent((90, 175, 255, 46))

        def alt_row(title_on, up):
            """The shape overlay.band_row builds, with the title moved."""
            img = '<img src="%s" width="200" height="24"%s>' % (
                faint, ' title="on the image"' if title_on in ("img", "both")
                else "")
            anchor = ('<a href="pdfpane:cur/9" title="on the anchor">%s</a>'
                      if title_on in ("a", "both")
                      else '<a href="pdfpane:cur/9">%s</a>')
            return '<div style="%s">%s</div>' % (self.ROW % (up, 20),
                                                 anchor % img)

        # ANSWERED 2026-08-27: all four titled rows raised a tooltip, the
        # one without did not. So the placement was never the problem and
        # the wrapped-title theory is dead -- which leaves the differences
        # between these rows and a real page's band. Two of them, below.
        #
        # The band a page actually draws is FULLY TRANSPARENT: BAND_LINK
        # and BAND_TEX are both translucent_png((0, 0, 0, 0)). Every row
        # above is a visible blue. The hand appears over the transparent
        # ones -- that is measured, in a real tab -- but the tooltip may
        # not take the same path through minihtml as the cursor does.
        clear = V.BAND_LINK
        g = (swatch
             + overlay.band_row(20, PAGE_H - 200, 200, 24, faint, PAGE_H,
                                "pdfpane:cur/9", 0, "as shipped")
             + alt_row("a", 160) + alt_row("img", 120)
             + alt_row("both", 80) + alt_row("none", 40)
             + swatch
             + overlay.band_row(20, PAGE_H - 200, 200, 24, clear, PAGE_H,
                                "pdfpane:cur/9", 0, "invisible band")
             + overlay.band_row(20, PAGE_H - 160, 40, 12, clear, PAGE_H,
                                "pdfpane:cur/9", 0, "invisible and small")
             + overlay.band_row(20, PAGE_H - 120, 40, 12, faint, PAGE_H,
                                "pdfpane:cur/9", 0, "visible and small"))

        pressed = []

        def clicked(href):
            pressed.append(href)
            print("PdfPane self-check: pointer probe click %s" % href)
            sublime.status_message(
                "PdfPane self-check: %d of 5 clickable bands answered"
                % len(set(pressed)))

        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:6px;">'
            '<b>Pointer probe (section 16)</b> -- this one is answered with '
            'the mouse and the eyes, and it decides whether the pointer over '
            'a PDF page can mean something.<br><br>'
            '<b>A.</b> Three bands on the blue page below, all identical to '
            'look at: the first is a link, the second an &lt;a&gt; with no '
            'href, the third a bare image. Report the pointer as HAND, ARROW '
            'or I-BEAM at <b>five</b> places: on each of the three bands, on '
            'the bare blue page between them, and in the empty space to the '
            'RIGHT of the page. Expected: hand on the first band only.'
            '</div>%s'
            '<div style="padding:6px;"><b>B.</b> One narrow link, 40 px wide, '
            'at the left of the page below. Report the pointer at its left '
            'edge and at the middle of the same line, 200 px to the right. '
            'Expected: hand only over the 40 px.</div>%s'
            '<div style="padding:6px;"><b>C.</b> Three links: plain, one '
            'carrying <tt>cursor: default</tt>, one carrying a nonsense '
            'declaration. Hover each, then <b>click all three</b>. Expected: '
            'three hands and three lines in the console. If the third does '
            'not answer, an unknown declaration costs an element its href -- '
            'which every row this package draws would then be risking.'
            '</div>%s'
            '<div style="padding:6px;"><b>D.</b> Rest the pointer on each of '
            'these for two seconds without moving: a link with a '
            '<tt>title</tt>, a link without, a bare image with a title, and '
            'a title containing a newline. Does a tooltip appear, on which, '
            'and is the last one two lines? The third is the interesting '
            'one -- a hover affordance with no anchor and no hand.'
            '</div>%s'
            '<div style="padding:6px;">And two more, away from here:<br>'
            '<b>E.</b> In a real PdfPane tab with the page narrower than the '
            'window, hover and click the empty space beside the paper. '
            'Pointer? And in a split window, does that click move focus to '
            'the PDF?<br>'
            '<b>F.</b> Right-click anywhere on a page. Does Sublime\'s own '
            'Cut/Copy/Paste menu open?</div>'
            '<div style="padding:6px;"><b>G.</b> The construct a page really '
            'draws -- the same negative-top row, the same transparent band '
            'inside an anchor. Five of them, top to bottom: the first is '
            '<b>overlay.band_row itself</b> and says <tt>as shipped</tt>; '
            'the four below it are the same shape with <tt>title</tt> on '
            'the <b>anchor</b>, on the <b>image</b>, on <b>both</b>, and on '
            'neither. Rest the pointer on each for two seconds. Which raise '
            'a tooltip, and what does each say? D said a title works on an '
            'anchor and on a bare image; in a real tab, on an image inside '
            'an anchor, nothing appeared.<br><br><b>Answered: all four fire, '
            'the untitled one does not.</b> So the placement was never it. '
            'On the SECOND page below are the two things left that differ '
            'from a real band: the top two rows are <b>fully transparent</b> '
            '-- which is what a link band and a text row really are, '
            '<tt>translucent_png((0,0,0,0))</tt> -- and the bottom two are '
            '<b>40x12 px</b>, the size of a short cross-reference rather '
            'than a 200x24 stripe. Hover all four. Do the invisible ones '
            'raise a tooltip? Do the small ones?</div>%s'
            '</body>' % (a, b, c, d, g),
            sublime.LAYOUT_BLOCK, clicked)])
        _keep.append(ps)

    def show_stack_probe(self, view):
        """Which of two overlapping hotspots receives the click?

        The one question M4 had to design around instead of answering. Every
        one of the 385 link rectangles in the fixture corpus sits under a
        line of text, so a page tiled with one hotspot per line covers every
        cross-reference in the document with a second clickable band. Nothing
        measured on this platform says which of two overlapping <a> rows wins
        -- emission order is the only structural fact available, and whether
        minihtml follows the CSS rule that a later positioned sibling paints
        and hits above an earlier one has never been tested.

        **Answered on ST 4200, 2026-08-18: the later row wins.** So the
        viewer resolves the overlap by emission order -- SyncTeX line
        targets first, the document's own links last, which keeps a
        cross-reference clickable without costing the line it sits on. This
        probe stays because the answer is a platform behaviour, not a fact
        about PdfPane, and the next platform may differ.

        Two bands, emitted FIRST then SECOND, overlapping in the middle
        third. Press the middle.
        """
        point = view.size()
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_stack")
        page_w, page_h = 240, 80
        page = '<div><img src="%s" width="%d" height="%d"></div>' % (
            _SWATCH, page_w, page_h)
        row = ("line-height:0; font-size:0; position:relative; "
               "top:-%dpx; margin-bottom:-%dpx;" % (page_h, page_h))

        def band(href, width, pad, src):
            return ('<div style="%s padding-left:%dpx;">'
                    '<a href="%s"><img src="%s" width="%d" height="%d">'
                    '</a></div>' % (row, pad, href, src, width, page_h))

        first = band("pdfpane:stack/first", 160, 0, _HIGHLIGHT)
        second = band("pdfpane:stack/second", 160, 80,
                      _translucent((255, 140, 0, 120)))

        def clicked(href):
            which = href.rsplit("/", 1)[-1]
            msg = ("STACKING: the %s band wins a click where two overlap "
                   "(href %s)" % (which.upper(), href))
            print("PdfPane self-check: " + msg)
            sublime.status_message("PdfPane self-check: " + msg)
            ps.update([sublime.Phantom(
                sublime.Region(point, point),
                '<body id="pdfpane" style="margin:0; padding:0;">'
                '<div style="padding:6px;">%s<br>Please add this line to the '
                'report: it decides whether a line hotspot may be drawn over '
                'a link.</div></body>' % msg,
                sublime.LAYOUT_BLOCK)])

        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:6px;">Stacking probe (section 12): two '
            'clickable bands lie over the rectangle below, the green one '
            'emitted first and the orange one second. They overlap in the '
            'middle. <b>Press the overlap</b> -- the answer says which of '
            'two hotspots on the same pixels receives the press, which is '
            'the one thing SyncTeX line hotspots currently have to avoid '
            'rather than rely on.</div>%s%s%s</body>'
            % (page, first, second),
            sublime.LAYOUT_BLOCK, clicked)])
        _keep.append(ps)


    def show_order_probe(self, view):
        """Many rows on one page: do they answer, and does their order matter?

        The probe five rounds in the editor came down to. A real page carries
        one overlay row per line of text -- dozens of them -- and everything
        measured before it used one band, or eight.

        TWO PHANTOMS, not one, and that is the whole design. The first
        version put an ordered column and a shuffled column side by side in a
        single phantom, and the answer came back "the first band of one
        column and the first two of the other" -- which measures neither
        order, because the two columns share a hit map and the shuffle
        poisons it for both. Whatever that says about minihtml, it cannot say
        anything about which order a page of targets should use. So each
        order gets a phantom to itself.
        """
        rows, band_h = 40, 14
        page_w, page_h = 560, 1300
        ys = [20 + i * 32 for i in range(rows)]
        # A fixed shuffle, not a random one: the report has to mean the same
        # thing every time it is run.
        shuffled = sorted(range(rows), key=lambda i: (i * 37) % rows)

        def build(name, colour, order):
            page = '<div><img src="%s" width="%d" height="%d"></div>' % (
                _SWATCH, page_w, page_h)
            bands = [
                '<div style="line-height:0; font-size:0; position:relative; '
                'top:-%dpx; margin-bottom:-%dpx; padding-left:30px;">'
                '<a href="pdfpane:order/%s/%d"><img src="%s" width="%d" '
                'height="%d"></a></div>'
                % (page_h - ys[i], band_h, name, i, _translucent(colour),
                   page_w - 60, band_h)
                for i in order]
            return page + "".join(bands)

        def clicked(href):
            _, which, number = href.rsplit("/", 2)
            msg = ("ORDER: press landed on the %s page, band %s of %d "
                   "(0 is the topmost)" % (which.upper(), number, rows))
            print("PdfPane self-check: " + msg)
            sublime.status_message("PdfPane self-check: " + msg)

        for name, colour, order, note in (
                ("sorted", (0, 220, 120, 120), list(range(rows)),
                 "written TOP TO BOTTOM"),
                ("shuffled", (255, 140, 0, 120), shuffled,
                 "the same positions, written in a SHUFFLED order")):
            point = view.size()
            ps = sublime.PhantomSet(view, "pdfpane_selfcheck_" + name)
            ps.update([sublime.Phantom(
                sublime.Region(point, point),
                '<body id="pdfpane" style="margin:0; padding:0;">'
                '<div style="padding:6px;">Row probe (section 13), %s page: '
                '%d bands, %s. This is the density and size a real page of '
                'text carries. <b>Press three of them, spread down the '
                'page.</b> The console names the band. Bands that answer '
                'with their own number mean a page can be tiled with click '
                'targets in this order; bands that stay silent mean it '
                'cannot.</div>%s</body>'
                % (name.upper(), rows, note, build(name, colour, order)),
                sublime.LAYOUT_BLOCK, clicked)])
            _keep.append(ps)


    def show_panel_probe(self, view):
        """Can a PANEL carry controls? The question M7 turns on.

        Sublime's find panel cannot have its unsupported buttons taken away:
        no API reaches panel chrome. The way out is our own panel -- but the
        API has no button of any kind either, in a panel or anywhere else.
        The only clickable thing a package can draw is minihtml, and a panel
        is a View, so the question is whether a View that happens to be a
        panel takes a phantom, gives it room, and delivers its press.

        Three things a measurement can answer here, and one that needs a
        finger. Measured: whether add_phantom is accepted at all, whether
        the panel's layout grows to fit it, and whether the input widget --
        a different kind of view, one line tall and dismissed on focus loss
        -- accepts one too. Pressed: whether the control answers, and
        whether pressing it leaves the panel open.
        """
        r = []
        window = self.window

        def measure(target, label):
            """(accepted, grew) for one panel view."""
            if target is None:
                r.append("  %-14s no view returned" % label)
                return
            before = target.layout_extent()[1]
            html = ('<body id="pdfpane" style="margin:0; padding:0;">'
                    '<div style="padding:4px;"><img src="%s" width="120" '
                    'height="40"></div></body>' % _SWATCH)
            try:
                pid = target.add_phantom("pdfpane_panel_probe",
                                         sublime.Region(target.size(),
                                                        target.size()),
                                         html, sublime.LAYOUT_BLOCK)
            except Exception as e:
                r.append("  %-14s add_phantom raised %s: %s"
                         % (label, type(e).__name__, e))
                return
            after = target.layout_extent()[1]
            r.append("  %-14s element=%-18s is_widget=%-5s  height %.0f -> "
                     "%.0f (%+.0f for a 40 px block)"
                     % (label, target.element() or "-",
                        bool(target.settings().get("is_widget")),
                        before, after, after - before))
            if pid:
                target.erase_phantoms("pdfpane_panel_probe")

        out = window.create_output_panel("pdfpane_probe", unlisted=True)
        out.set_read_only(False)
        out.run_command("append", {"characters": "PdfPane panel probe"})
        measure(out, "output panel")

        # The input widget, measured and put away again rather than shown:
        # it takes the keyboard, and the report is what has the focus now.
        try:
            widget = window.show_input_panel("PdfPane probe:", "", None,
                                             None, None)
            measure(widget, "input widget")
        finally:
            window.run_command("hide_panel")

        io_panel = getattr(window, "create_io_panel", None)
        r.append("  create_io_panel  %s"
                 % ("available (an output panel WITH an input box, one call)"
                    if io_panel else
                    "not on this build -- added in 4200, and the package "
                    "declares >=4107"))

        print("PdfPane self-check: panel probe")
        for line in r:
            print(line)

        # And the half no measurement can reach: does a control in a panel
        # answer a press, and does the panel survive it?
        answered = []

        def pressed(href):
            answered.append(href)
            message = ("PANEL CONTROL DELIVERED: %s -- now say whether the "
                       "panel is still open" % href)
            print("PdfPane self-check: " + message)
            sublime.status_message("PdfPane self-check: " + message)

        controls = "".join(
            '<a href="pdfpane:panel/%s" style="padding:0 8px;">[ %s ]</a>'
            % (name, name) for name in ("prev", "next", "case"))
        ps = sublime.PhantomSet(out, "pdfpane_panel_controls")
        ps.update([sublime.Phantom(
            sublime.Region(out.size(), out.size()),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:4px;">%s</div></body>' % controls,
            sublime.LAYOUT_BLOCK, pressed)])
        _keep.append(ps)
        window.run_command("show_panel", {"panel": "output.pdfpane_probe"})

        point = view.size()
        note = sublime.PhantomSet(view, "pdfpane_selfcheck_panel")
        note.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:6px;">Panel probe (section 14): a panel is '
            'open below with three controls in it -- [ prev ] [ next ] '
            '[ case ]. This is the whole of M7: Sublime has no button in its '
            'API, so our own search panel would have to draw its controls in '
            'minihtml, and only a press can say whether that works in a '
            'panel.<br><br>'
            'Three answers, please:<br>'
            '&nbsp;1. do the three controls appear in the panel at all?<br>'
            '&nbsp;2. does pressing one report itself in the status bar?<br>'
            '&nbsp;3. does the panel stay open after the press, and does the '
            'caret stay where it was?<br><br>'
            'The measured half is in the console under "panel probe". Close '
            'the panel with escape when you are done.</div></body>',
            sublime.LAYOUT_BLOCK)])
        _keep.append(note)

    def show_cursor_probe(self, view):
        """Which `cursor` value gives a click target the view's own pointer?

        The page has to be one big click target so that pressing it focuses
        the tab -- Sublime does not move focus for a press that lands on a
        phantom, and a mouse binding never sees one. The cost is the
        pointer: an <a> reports the whole document as a hyperlink.

        `cursor` IS honoured -- `cursor: default` turns the hand into an
        arrow, measured here. But an arrow is not what this view shows
        either: a phantom lives in a text view, whose pointer is an I-beam.
        So the question is not whether the property works but which VALUE
        reaches the I-beam, and unsupported values evidently fall back to
        the arrow rather than being ignored.

        Every plausible spelling, one row each, against the view's own
        pointer in the gap beside them.
        """
        point = view.size()
        ps = sublime.PhantomSet(view, "pdfpane_selfcheck_cursor")
        variants = ["", "auto", "inherit", "initial", "text", "ibeam",
                    "i-beam", "vertical-text", "default", "arrow", "pointer"]
        rows = []
        for i, value in enumerate(variants):
            label = value or "nothing asked (a plain link)"
            rows.append(
                '<div style="padding:3px 0 0 0;">%-14s</div>'
                '<div><a href="pdfpane:cursor/%d"%s>'
                '<img src="%s" width="300" height="22"></a></div>'
                % (label, i,
                   ' style="cursor: %s;"' % value if value else "",
                   _HIGHLIGHT))

        def clicked(href):
            which = int(href.rsplit("/", 1)[-1])
            msg = ("CURSOR: pressed %r"
                   % (variants[which] or "the plain link"))
            print("PdfPane self-check: " + msg)
            sublime.status_message("PdfPane self-check: " + msg)

        # The same declaration again, but in the construct a page actually
        # uses: an <a> inside a lifted row <div>, with the <img> inside
        # that. A bare <a> in this view takes `cursor: default` and a row
        # like this one, reportedly, does not -- so the question is which
        # element the pointer comes from.
        page_w, page_h, band_h = 420, 220, 24
        rows2 = ['<div><img src="%s" width="%d" height="%d"></div>'
                 % (_SWATCH, page_w, page_h)]
        wheres = [("on the <a>", "", "cursor: default;", ""),
                  ("on the row <div>", "cursor: default;", "", ""),
                  ("on the <img>", "", "", "cursor: default;"),
                  ("on all three", "cursor: default;", "cursor: default;",
                   "cursor: default;")]
        for i, (label, on_div, on_a, on_img) in enumerate(wheres):
            y = 20 + i * 48
            rows2.append(
                '<div style="line-height:0; font-size:0; position:relative; '
                'top:-%dpx; margin-bottom:-%dpx; padding-left:30px; %s">'
                '<a href="pdfpane:cursor/9%d"%s><img src="%s" width="%d" '
                'height="%d"%s></a></div>'
                % (page_h - y, band_h, on_div, i,
                   ' style="%s"' % on_a if on_a else "", _HIGHLIGHT,
                   page_w - 60, band_h,
                   ' style="%s"' % on_img if on_img else ""))

        ps.update([sublime.Phantom(
            sublime.Region(point, point),
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div style="padding:6px;">Cursor probe (section 14): eleven '
            'clickable bands, each asking for a different pointer, labelled '
            'with what it asks for. <b>Hover down the list, and hover the '
            'text of this paragraph for comparison.</b> Report the first '
            'value that matches, or say none do.</div>%s'
            '<div style="padding:8px 6px 4px 6px;">And the same declaration '
            'in the construct a real page uses -- a lifted row, an anchor '
            'inside it, an image inside that -- since a bare anchor takes it '
            'and a row like this one may not. The four bands below ask for '
            '<b>cursor: default</b> in four places, top to bottom: on the '
            'anchor, on the row, on the image, on all three. <b>Hover each '
            'and say which show an arrow.</b></div>%s</body>'
            % ("".join(rows), "".join(rows2)),
            sublime.LAYOUT_BLOCK, clicked)])
        _keep.append(ps)
